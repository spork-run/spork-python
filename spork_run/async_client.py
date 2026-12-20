from __future__ import annotations

import asyncio
import json
import random
import urllib.parse
from typing import Any, Awaitable, Callable, Iterable, Sequence, TypeVar, cast

from .client import (
    IDEMPOTENT_TOOL_PATHS,
    SDK_HEADER,
    FileInput,
    SporkClient,
    build_jobs_path,
    build_upload,
    decode_binary_response,
    decode_json_response,
    decode_raw_text_response,
    parse_retry_after,
)
from .constants import DEFAULT_BASE_URL, Endpoints
from .errors import BinaryResult, RawTextResult, SporkTimeoutError, SporkTransportError
from .types import (
    BillingPacksResponse,
    CreateBillingPortalResponse,
    CreateCheckoutResponse,
    EstimateCostResponse,
    GenerateImageResponse,
    GetBalanceResponse,
    GetJobResponse,
    HtmlToPdfResponse,
    ListJobsResponse,
    ListSubscriptionsResponse,
    ListWebhookDeliveriesResponse,
    PurgeJobResponse,
    RemoveBackgroundResponse,
    RotateWebhookSecretResponse,
    ScreenshotWebsiteResponse,
    TestWebhookResponse,
    TranscribeAudioResponse,
    TransformImageResponse,
    UrlToJsonResponse,
    UrlToMarkdownResponse,
    UsageResponse,
    WebhookSecretResponse,
)

TItem = TypeVar("TItem")
TOut = TypeVar("TOut")
AsyncTransport = Callable[
    [str, str, dict[str, str], bytes | None, float],
    Awaitable[tuple[int, dict[str, str], bytes]],
]


class AsyncSporkClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 60.0,
        max_retries: int = 2,
        auto_idempotency_key: bool = False,
        transport: AsyncTransport | None = None,
    ) -> None:
        self._sync = SporkClient(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            auto_idempotency_key=auto_idempotency_key,
        )
        self._transport = transport

    def __repr__(self) -> str:
        return f"AsyncSporkClient(base_url={self._sync._base_url!r}, api_key='[REDACTED]')"

    async def __aenter__(self) -> AsyncSporkClient:
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        return None

    @staticmethod
    def new_idempotency_key() -> str:
        return SporkClient.new_idempotency_key()

    @classmethod
    def from_httpx(
        cls,
        httpx_client: Any,
        api_key: str | None = None,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 60.0,
        max_retries: int = 2,
        auto_idempotency_key: bool = False,
    ) -> AsyncSporkClient:
        """Create an AsyncSporkClient backed by an httpx.AsyncClient (pooled, true async I/O)."""
        async def _httpx_transport(
            method: str, url: str, headers: dict[str, str], data: bytes | None, req_timeout: float
        ) -> tuple[int, dict[str, str], bytes]:
            resp = await httpx_client.request(
                method, url, headers=headers, content=data, timeout=req_timeout, follow_redirects=False
            )
            return resp.status_code, dict(resp.headers), resp.content

        return cls(
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            auto_idempotency_key=auto_idempotency_key,
            transport=_httpx_transport,
        )

    async def _execute(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        raw_body: bytes | None = None,
        content_type: str | None = None,
        accept: str = "application/json",
        idempotency_key: str | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        if self._transport is None:
            return await asyncio.to_thread(
                self._sync._execute,
                method,
                path,
                payload,
                raw_body=raw_body,
                content_type=content_type,
                accept=accept,
                idempotency_key=idempotency_key,
            )

        clean_path = path.split("?", 1)[0]
        if not idempotency_key and self._sync._auto_idempotency_key and method == "POST" and clean_path in IDEMPOTENT_TOOL_PATHS:
            idempotency_key = SporkClient.new_idempotency_key()

        headers = {
            "Authorization": f"Bearer {self._sync._api_key}",
            "Accept": accept,
            "User-Agent": SDK_HEADER,
            "X-Spork-SDK": SDK_HEADER,
        }
        data: bytes | None = raw_body
        if data is not None:
            if content_type:
                headers["Content-Type"] = content_type
        elif payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key

        can_retry = method == "GET" or (bool(idempotency_key) and clean_path in IDEMPOTENT_TOOL_PATHS)
        attempts = (1 + self._sync._max_retries) if can_retry else 1
        url = f"{self._sync._base_url}{path}"

        status = 0
        resp_headers: dict[str, str] = {}
        body = b""
        for i in range(attempts):
            try:
                status, raw_headers, body = await self._transport(method, url, headers, data, self._sync._timeout)
                resp_headers = {k.lower(): v for k, v in raw_headers.items()}
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if not can_retry or i == attempts - 1:
                    if isinstance(exc, TimeoutError) or "timeout" in type(exc).__name__.lower():
                        raise SporkTimeoutError(f"Spork API request timed out: {exc}") from exc
                    raise SporkTransportError(f"Spork API transport error: {exc}") from exc
                await asyncio.sleep(min(4.0, 0.3 * (2**i) + random.uniform(0.0, 0.4)))
                continue
            if not can_retry or i == attempts - 1 or status not in (429, 502, 503, 504):
                break
            retry_after = parse_retry_after(resp_headers.get("retry-after"))
            if retry_after is not None and retry_after > 30:
                break
            jitter = random.uniform(0.0, 0.4)
            delay = (retry_after + jitter) if (retry_after is not None and retry_after > 0) else min(4.0, 0.3 * (2**i) + jitter)
            await asyncio.sleep(delay)

        return status, resp_headers, body

    async def _request_json(
        self, method: str, path: str, payload: dict[str, Any] | None = None, *, idempotency_key: str | None = None
    ) -> dict[str, Any]:
        status, headers, body = await self._execute(method, path, payload, accept="application/json", idempotency_key=idempotency_key)
        return decode_json_response(status, headers, body)

    async def _request_binary(
        self, method: str, path: str, payload: dict[str, Any] | None = None, *, idempotency_key: str | None = None
    ) -> BinaryResult:
        status, headers, body = await self._execute(
            method, path, payload, accept="application/octet-stream, image/*, application/pdf", idempotency_key=idempotency_key
        )
        return decode_binary_response(status, headers, body)

    async def batch(
        self,
        items: Sequence[TItem] | Iterable[TItem],
        worker: Callable[[TItem], Awaitable[TOut]],
        *,
        concurrency: int = 8,
        return_exceptions: bool = False,
    ) -> list[Any]:
        item_list = list(items)
        if not item_list:
            return []
        sem = asyncio.Semaphore(max(1, int(concurrency)))

        async def run_one(item: TItem) -> Any:
            async with sem:
                return await worker(item)

        tasks = [asyncio.create_task(run_one(item)) for item in item_list]
        if return_exceptions:
            return list(await asyncio.gather(*tasks, return_exceptions=True))
        try:
            return list(await asyncio.gather(*tasks))
        except BaseException:
            for t in tasks:
                if not t.done():
                    t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise

    async def get_balance(self) -> GetBalanceResponse:
        return cast(GetBalanceResponse, await self._request_json("GET", Endpoints.BALANCE))

    async def estimate_cost(self, **params: Any) -> EstimateCostResponse:
        return cast(EstimateCostResponse, await self._request_json("POST", Endpoints.ESTIMATE, params))

    async def list_jobs(
        self, limit: int = 25, *, tool: str | None = None, status: str | None = None, cursor: str | None = None
    ) -> ListJobsResponse:
        return cast(ListJobsResponse, await self._request_json("GET", build_jobs_path(limit=limit, tool=tool, status=status, cursor=cursor)))

    async def get_job(self, job_id: str) -> GetJobResponse:
        return cast(GetJobResponse, await self._request_json("GET", f"{Endpoints.JOBS}/{urllib.parse.quote(job_id, safe='')}"))

    async def delete_job(self, job_id: str) -> PurgeJobResponse:
        return cast(PurgeJobResponse, await self._request_json("DELETE", f"{Endpoints.JOBS}/{urllib.parse.quote(job_id, safe='')}"))

    async def download_job(self, job_id: str) -> BinaryResult:
        return await self._request_binary("GET", f"{Endpoints.JOBS}/{urllib.parse.quote(job_id, safe='')}/download")

    async def get_usage(self, days: int = 30) -> UsageResponse:
        return cast(UsageResponse, await self._request_json("GET", f"{Endpoints.USAGE}?days={max(1, min(30, int(days)))}"))

    async def get_billing_packs(self) -> BillingPacksResponse:
        return cast(BillingPacksResponse, await self._request_json("GET", Endpoints.BILLING_PACKS))

    async def list_billing_subscriptions(self) -> ListSubscriptionsResponse:
        return cast(ListSubscriptionsResponse, await self._request_json("GET", Endpoints.BILLING_SUBSCRIPTIONS))

    async def create_billing_checkout(
        self,
        *,
        success_url: str,
        cancel_url: str,
        pack_id: str | None = None,
        plan_id: str | None = None,
    ) -> CreateCheckoutResponse:
        payload: dict[str, Any] = {"success_url": success_url, "cancel_url": cancel_url}
        if pack_id is not None:
            payload["pack_id"] = pack_id
        if plan_id is not None:
            payload["plan_id"] = plan_id
        return cast(CreateCheckoutResponse, await self._request_json("POST", Endpoints.BILLING_CHECKOUT, payload))

    async def create_billing_portal(self, *, return_url: str) -> CreateBillingPortalResponse:
        return cast(CreateBillingPortalResponse, await self._request_json("POST", Endpoints.BILLING_PORTAL, {"return_url": return_url}))

    async def remove_background(self, *, idempotency_key: str | None = None, **params: Any) -> RemoveBackgroundResponse:
        return cast(RemoveBackgroundResponse, await self._request_json("POST", Endpoints.BG_REMOVE, {**params, "response": "json"}, idempotency_key=idempotency_key))

    async def remove_background_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return await self._request_binary("POST", Endpoints.BG_REMOVE, {**params, "response": "binary"}, idempotency_key=idempotency_key)

    async def remove_background_file(
        self,
        file: FileInput,
        filename: str | None = None,
        *,
        content_type: str | None = None,
        bg_image_file: FileInput | None = None,
        idempotency_key: str | None = None,
        **params: Any,
    ) -> RemoveBackgroundResponse:
        ct, body = await asyncio.to_thread(
            build_upload, "image_file", file, filename, content_type, {**params, "response": "json"}, {"bg_image_file": bg_image_file}
        )
        status, headers, raw = await self._execute("POST", Endpoints.BG_REMOVE, raw_body=body, content_type=ct, accept="application/json", idempotency_key=idempotency_key)
        return cast(RemoveBackgroundResponse, decode_json_response(status, headers, raw))

    async def remove_background_file_binary(
        self,
        file: FileInput,
        filename: str | None = None,
        *,
        content_type: str | None = None,
        bg_image_file: FileInput | None = None,
        idempotency_key: str | None = None,
        **params: Any,
    ) -> BinaryResult:
        ct, body = await asyncio.to_thread(
            build_upload, "image_file", file, filename, content_type, {**params, "response": "binary"}, {"bg_image_file": bg_image_file}
        )
        status, headers, raw = await self._execute("POST", Endpoints.BG_REMOVE, raw_body=body, content_type=ct, accept="application/octet-stream, image/*", idempotency_key=idempotency_key)
        return decode_binary_response(status, headers, raw)

    async def image_transform(self, *, idempotency_key: str | None = None, **params: Any) -> TransformImageResponse:
        return cast(TransformImageResponse, await self._request_json("POST", Endpoints.IMAGE, {**params, "response": "json"}, idempotency_key=idempotency_key))

    async def image_transform_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return await self._request_binary("POST", Endpoints.IMAGE, {**params, "response": "binary"}, idempotency_key=idempotency_key)

    async def image_transform_file(
        self,
        file: FileInput,
        filename: str | None = None,
        *,
        content_type: str | None = None,
        watermark_file: FileInput | None = None,
        idempotency_key: str | None = None,
        **params: Any,
    ) -> TransformImageResponse:
        ct, body = await asyncio.to_thread(
            build_upload, "image_file", file, filename, content_type, {**params, "response": "json"}, {"watermark_file": watermark_file}
        )
        status, headers, raw = await self._execute("POST", Endpoints.IMAGE, raw_body=body, content_type=ct, accept="application/json", idempotency_key=idempotency_key)
        return cast(TransformImageResponse, decode_json_response(status, headers, raw))

    async def image_transform_file_binary(
        self,
        file: FileInput,
        filename: str | None = None,
        *,
        content_type: str | None = None,
        watermark_file: FileInput | None = None,
        idempotency_key: str | None = None,
        **params: Any,
    ) -> BinaryResult:
        ct, body = await asyncio.to_thread(
            build_upload, "image_file", file, filename, content_type, {**params, "response": "binary"}, {"watermark_file": watermark_file}
        )
        status, headers, raw = await self._execute("POST", Endpoints.IMAGE, raw_body=body, content_type=ct, accept="application/octet-stream, image/*", idempotency_key=idempotency_key)
        return decode_binary_response(status, headers, raw)

    async def html_to_pdf(self, *, idempotency_key: str | None = None, **params: Any) -> HtmlToPdfResponse:
        return cast(HtmlToPdfResponse, await self._request_json("POST", Endpoints.PDF, {**params, "response": "json"}, idempotency_key=idempotency_key))

    async def html_to_pdf_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return await self._request_binary("POST", Endpoints.PDF, {**params, "response": "binary"}, idempotency_key=idempotency_key)

    async def screenshot(self, *, idempotency_key: str | None = None, **params: Any) -> ScreenshotWebsiteResponse:
        return cast(ScreenshotWebsiteResponse, await self._request_json("POST", Endpoints.SCREENSHOT, {**params, "response": "json"}, idempotency_key=idempotency_key))

    async def screenshot_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return await self._request_binary("POST", Endpoints.SCREENSHOT, {**params, "response": "binary"}, idempotency_key=idempotency_key)

    async def url_to_markdown(
        self, url: str, *, webhook_url: str | None = None, idempotency_key: str | None = None, **params: Any
    ) -> UrlToMarkdownResponse:
        payload: dict[str, Any] = {"url": url, **params}
        if webhook_url:
            payload["webhook_url"] = webhook_url
        return cast(UrlToMarkdownResponse, await self._request_json("POST", Endpoints.MARKDOWN, payload, idempotency_key=idempotency_key))

    async def url_to_json(self, *, idempotency_key: str | None = None, **params: Any) -> UrlToJsonResponse:
        return cast(UrlToJsonResponse, await self._request_json("POST", Endpoints.EXTRACT, params, idempotency_key=idempotency_key))

    async def transcribe(self, *, idempotency_key: str | None = None, **params: Any) -> TranscribeAudioResponse:
        return cast(TranscribeAudioResponse, await self._request_json("POST", Endpoints.TRANSCRIBE, {**params, "response": "json"}, idempotency_key=idempotency_key))

    async def transcribe_raw(self, *, idempotency_key: str | None = None, **params: Any) -> RawTextResult:
        status, headers, raw = await self._execute(
            "POST", Endpoints.TRANSCRIBE, {**params, "response": "raw"}, accept="text/plain, text/vtt, application/x-subrip", idempotency_key=idempotency_key
        )
        return decode_raw_text_response(status, headers, raw)

    async def transcribe_file(
        self, file: FileInput, filename: str | None = None, *, content_type: str | None = None, idempotency_key: str | None = None, **params: Any
    ) -> TranscribeAudioResponse:
        ct, body = await asyncio.to_thread(build_upload, "file", file, filename, content_type, {**params, "response": "json"})
        status, headers, raw = await self._execute("POST", Endpoints.TRANSCRIBE, raw_body=body, content_type=ct, accept="application/json", idempotency_key=idempotency_key)
        return cast(TranscribeAudioResponse, decode_json_response(status, headers, raw))

    async def transcribe_file_raw(
        self, file: FileInput, filename: str | None = None, *, content_type: str | None = None, idempotency_key: str | None = None, **params: Any
    ) -> RawTextResult:
        ct, body = await asyncio.to_thread(build_upload, "file", file, filename, content_type, {**params, "response": "raw"})
        status, headers, raw = await self._execute(
            "POST", Endpoints.TRANSCRIBE, raw_body=body, content_type=ct, accept="text/plain, text/vtt, application/x-subrip", idempotency_key=idempotency_key
        )
        return decode_raw_text_response(status, headers, raw)

    async def generate_image(self, *, idempotency_key: str | None = None, **params: Any) -> GenerateImageResponse:
        return cast(GenerateImageResponse, await self._request_json("POST", Endpoints.IMAGE_GENERATE, {**params, "response": "json"}, idempotency_key=idempotency_key))

    async def generate_image_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return await self._request_binary("POST", Endpoints.IMAGE_GENERATE, {**params, "response": "binary"}, idempotency_key=idempotency_key)

    async def get_webhook_secret(self) -> WebhookSecretResponse:
        return cast(WebhookSecretResponse, await self._request_json("GET", Endpoints.WEBHOOK_SECRET))

    async def rotate_webhook_secret(self) -> RotateWebhookSecretResponse:
        return cast(RotateWebhookSecretResponse, await self._request_json("POST", Endpoints.WEBHOOK_SECRET_ROTATE, {}))

    async def test_webhook(self, webhook_url: str, *, webhook_format: str | None = None) -> TestWebhookResponse:
        payload: dict[str, Any] = {"webhook_url": webhook_url}
        if webhook_format:
            payload["webhook_format"] = webhook_format
        return cast(TestWebhookResponse, await self._request_json("POST", Endpoints.WEBHOOK_TEST, payload))

    async def list_webhook_deliveries(self, limit: int = 25) -> ListWebhookDeliveriesResponse:
        return cast(ListWebhookDeliveriesResponse, await self._request_json("GET", f"{Endpoints.WEBHOOK_DELIVERIES}?limit={max(1, min(100, int(limit)))}"))
