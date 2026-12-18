from __future__ import annotations

import concurrent.futures
import json
import random
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, Callable, Iterable, Sequence, TypeVar, cast

from .constants import DEFAULT_BASE_URL, Endpoints
from .errors import BinaryResult, SporkApiError
from .types import (
    BillingPacksResponse,
    EstimateCostResponse,
    GenerateImageResponse,
    GetBalanceResponse,
    GetJobResponse,
    HtmlToPdfResponse,
    ListJobsResponse,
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

SDK_VERSION = "0.1.0"
SDK_HEADER = f"spork-python/{SDK_VERSION}"
IDEMPOTENT_TOOL_PATHS = frozenset(
    {
        Endpoints.BG_REMOVE,
        Endpoints.IMAGE,
        Endpoints.PDF,
        Endpoints.SCREENSHOT,
        Endpoints.MARKDOWN,
        Endpoints.EXTRACT,
        Endpoints.TRANSCRIBE,
        Endpoints.IMAGE_GENERATE,
    }
)

TItem = TypeVar("TItem")
TOut = TypeVar("TOut")
SyncOpener = Callable[[urllib.request.Request, float], tuple[int, dict[str, str], bytes]]


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


def parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        parsed = float(value.strip())
        return parsed if parsed >= 0 else None
    except ValueError:
        return None


def build_jobs_path(
    limit: int = 25,
    tool: str | None = None,
    status: str | None = None,
    cursor: str | None = None,
) -> str:
    params: dict[str, str] = {"limit": str(max(1, min(50, int(limit))))}
    if tool:
        params["tool"] = tool
    if status:
        params["status"] = status
    if cursor:
        params["cursor"] = cursor
    return f"{Endpoints.JOBS}?{urllib.parse.urlencode(params)}"


def decode_json_response(status: int, headers: dict[str, str], body: bytes) -> dict[str, Any]:
    req_id = headers.get("x-request-id")
    retry_after = parse_retry_after(headers.get("retry-after"))
    try:
        parsed = json.loads(body.decode("utf-8")) if body else {}
        if not isinstance(parsed, dict):
            raise ValueError("non-object")
    except Exception:
        if 200 <= status < 300:
            raise SporkApiError(status, "invalid_response", "Non-JSON response on 2xx status.", req_id, {}, retry_after)
        parsed = {}
    if status < 200 or status >= 300:
        raise SporkApiError(
            status=status,
            code=str(parsed.get("error") or f"http_{status}"),
            message=str(parsed.get("message") or f"Spork API error (HTTP {status})"),
            request_id=req_id,
            details=parsed,
            retry_after_seconds=retry_after,
        )
    return parsed


def decode_binary_response(status: int, headers: dict[str, str], body: bytes) -> BinaryResult:
    if status < 200 or status >= 300:
        retry_after = parse_retry_after(headers.get("retry-after"))
        try:
            parsed = json.loads(body.decode("utf-8")) if body else {}
            if not isinstance(parsed, dict):
                parsed = {}
        except Exception:
            parsed = {}
        raise SporkApiError(
            status=status,
            code=str(parsed.get("error") or f"http_{status}"),
            message=str(parsed.get("message") or f"Spork API error (HTTP {status})"),
            request_id=headers.get("x-request-id"),
            details=parsed,
            retry_after_seconds=retry_after,
        )
    credits_raw = headers.get("x-credits-charged", "0")
    credits_charged = int(credits_raw) if credits_raw.isdigit() else 0
    return BinaryResult(
        data=body,
        content_type=headers.get("content-type", "application/octet-stream"),
        job_id=headers.get("x-job-id"),
        credits_charged=credits_charged,
        result_url=headers.get("x-result-url") or None,
    )


class SporkClient:
    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 60.0,
        max_retries: int = 2,
        auto_idempotency_key: bool = False,
        opener: SyncOpener | None = None,
    ) -> None:
        if not api_key or not api_key.strip():
            raise ValueError("SporkClient requires a non-empty api_key.")
        parsed = urllib.parse.urlparse(base_url.strip())
        if parsed.scheme not in ("https", "http") or not parsed.netloc:
            raise ValueError("SporkClient base_url must be a valid https:// or http:// URL.")
        self._api_key = api_key.strip()
        self._base_url = base_url.strip().rstrip("/")
        self._timeout = max(1.0, float(timeout))
        self._max_retries = max(0, min(5, int(max_retries)))
        self._auto_idempotency_key = bool(auto_idempotency_key)
        self._url_opener = urllib.request.build_opener(_NoRedirectHandler())
        self._opener = opener or self._default_open

    @staticmethod
    def new_idempotency_key() -> str:
        return str(uuid.uuid4())

    def _default_open(self, req: urllib.request.Request, timeout: float) -> tuple[int, dict[str, str], bytes]:
        try:
            with self._url_opener.open(req, timeout=timeout) as resp:
                headers = {k.lower(): v for k, v in resp.headers.items()}
                return resp.status, headers, resp.read()
        except urllib.error.HTTPError as exc:
            try:
                headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
                body = exc.read() if exc.fp else b""
                return exc.code, headers, body
            finally:
                exc.close()

    def _execute(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        accept: str = "application/json",
        idempotency_key: str | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        clean_path = path.split("?", 1)[0]
        if not idempotency_key and self._auto_idempotency_key and method == "POST" and clean_path in IDEMPOTENT_TOOL_PATHS:
            idempotency_key = self.new_idempotency_key()

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": accept,
            "User-Agent": SDK_HEADER,
            "X-Spork-SDK": SDK_HEADER,
        }
        data: bytes | None = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key

        can_retry = method == "GET" or (bool(idempotency_key) and clean_path in IDEMPOTENT_TOOL_PATHS)
        attempts = (1 + self._max_retries) if can_retry else 1
        url = f"{self._base_url}{path}"

        status = 0
        resp_headers: dict[str, str] = {}
        body = b""
        for i in range(attempts):
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                status, resp_headers, body = self._opener(req, self._timeout)
            except (urllib.error.URLError, TimeoutError, OSError):
                if not can_retry or i == attempts - 1:
                    raise
                time.sleep(min(4.0, 0.3 * (2**i)))
                continue
            if not can_retry or i == attempts - 1 or status not in (429, 502, 503):
                break
            retry_after = parse_retry_after(resp_headers.get("retry-after"))
            if status == 429 and retry_after is not None and retry_after > 30:
                break
            jitter = random.uniform(0.0, 0.4)
            delay = min(15.0, retry_after + jitter) if (retry_after is not None and retry_after > 0) else min(4.0, 0.3 * (2**i) + jitter)
            time.sleep(delay)

        return status, resp_headers, body

    def _request_json(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        status, headers, body = self._execute(method, path, payload, accept="application/json", idempotency_key=idempotency_key)
        return decode_json_response(status, headers, body)

    def _request_binary(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        idempotency_key: str | None = None,
    ) -> BinaryResult:
        status, headers, body = self._execute(
            method, path, payload, accept="application/octet-stream, image/*, application/pdf", idempotency_key=idempotency_key
        )
        return decode_binary_response(status, headers, body)

    def batch(
        self,
        items: Sequence[TItem] | Iterable[TItem],
        worker: Callable[[TItem], TOut],
        *,
        concurrency: int = 8,
    ) -> list[TOut]:
        item_list = list(items)
        if not item_list:
            return []
        max_workers = max(1, min(int(concurrency), len(item_list)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
            return list(pool.map(worker, item_list))

    def get_balance(self) -> GetBalanceResponse:
        return cast(GetBalanceResponse, self._request_json("GET", Endpoints.BALANCE))

    def estimate_cost(self, **params: Any) -> EstimateCostResponse:
        return cast(EstimateCostResponse, self._request_json("POST", Endpoints.ESTIMATE, params))

    def list_jobs(
        self, limit: int = 25, *, tool: str | None = None, status: str | None = None, cursor: str | None = None
    ) -> ListJobsResponse:
        return cast(ListJobsResponse, self._request_json("GET", build_jobs_path(limit=limit, tool=tool, status=status, cursor=cursor)))

    def get_job(self, job_id: str) -> GetJobResponse:
        return cast(GetJobResponse, self._request_json("GET", f"{Endpoints.JOBS}/{urllib.parse.quote(job_id, safe='')}"))

    def delete_job(self, job_id: str) -> PurgeJobResponse:
        return cast(PurgeJobResponse, self._request_json("DELETE", f"{Endpoints.JOBS}/{urllib.parse.quote(job_id, safe='')}"))

    def download_job(self, job_id: str) -> BinaryResult:
        return self._request_binary("GET", f"{Endpoints.JOBS}/{urllib.parse.quote(job_id, safe='')}/download")

    def get_usage(self, days: int = 30) -> UsageResponse:
        return cast(UsageResponse, self._request_json("GET", f"{Endpoints.USAGE}?days={max(1, min(30, int(days)))}"))

    def get_billing_packs(self) -> BillingPacksResponse:
        return cast(BillingPacksResponse, self._request_json("GET", Endpoints.BILLING_PACKS))

    def remove_background(self, *, idempotency_key: str | None = None, **params: Any) -> RemoveBackgroundResponse:
        return cast(RemoveBackgroundResponse, self._request_json("POST", Endpoints.BG_REMOVE, {**params, "response": "json"}, idempotency_key=idempotency_key))

    def remove_background_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return self._request_binary("POST", Endpoints.BG_REMOVE, {**params, "response": "binary"}, idempotency_key=idempotency_key)

    def image_transform(self, *, idempotency_key: str | None = None, **params: Any) -> TransformImageResponse:
        return cast(TransformImageResponse, self._request_json("POST", Endpoints.IMAGE, {**params, "response": "json"}, idempotency_key=idempotency_key))

    def image_transform_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return self._request_binary("POST", Endpoints.IMAGE, {**params, "response": "binary"}, idempotency_key=idempotency_key)

    def html_to_pdf(self, *, idempotency_key: str | None = None, **params: Any) -> HtmlToPdfResponse:
        return cast(HtmlToPdfResponse, self._request_json("POST", Endpoints.PDF, {**params, "response": "json"}, idempotency_key=idempotency_key))

    def html_to_pdf_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return self._request_binary("POST", Endpoints.PDF, {**params, "response": "binary"}, idempotency_key=idempotency_key)

    def screenshot(self, *, idempotency_key: str | None = None, **params: Any) -> ScreenshotWebsiteResponse:
        return cast(ScreenshotWebsiteResponse, self._request_json("POST", Endpoints.SCREENSHOT, {**params, "response": "json"}, idempotency_key=idempotency_key))

    def screenshot_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return self._request_binary("POST", Endpoints.SCREENSHOT, {**params, "response": "binary"}, idempotency_key=idempotency_key)

    def url_to_markdown(
        self, url: str, *, webhook_url: str | None = None, idempotency_key: str | None = None, **params: Any
    ) -> UrlToMarkdownResponse:
        payload: dict[str, Any] = {"url": url, **params}
        if webhook_url:
            payload["webhook_url"] = webhook_url
        return cast(UrlToMarkdownResponse, self._request_json("POST", Endpoints.MARKDOWN, payload, idempotency_key=idempotency_key))

    def url_to_json(self, *, idempotency_key: str | None = None, **params: Any) -> UrlToJsonResponse:
        return cast(UrlToJsonResponse, self._request_json("POST", Endpoints.EXTRACT, params, idempotency_key=idempotency_key))

    def transcribe(self, *, idempotency_key: str | None = None, **params: Any) -> TranscribeAudioResponse:
        return cast(TranscribeAudioResponse, self._request_json("POST", Endpoints.TRANSCRIBE, params, idempotency_key=idempotency_key))

    def generate_image(self, *, idempotency_key: str | None = None, **params: Any) -> GenerateImageResponse:
        return cast(GenerateImageResponse, self._request_json("POST", Endpoints.IMAGE_GENERATE, {**params, "response": "json"}, idempotency_key=idempotency_key))

    def generate_image_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return self._request_binary("POST", Endpoints.IMAGE_GENERATE, {**params, "response": "binary"}, idempotency_key=idempotency_key)

    def get_webhook_secret(self) -> WebhookSecretResponse:
        return cast(WebhookSecretResponse, self._request_json("GET", Endpoints.WEBHOOK_SECRET))

    def rotate_webhook_secret(self) -> RotateWebhookSecretResponse:
        return cast(RotateWebhookSecretResponse, self._request_json("POST", Endpoints.WEBHOOK_SECRET_ROTATE, {}))

    def test_webhook(self, webhook_url: str) -> TestWebhookResponse:
        return cast(TestWebhookResponse, self._request_json("POST", Endpoints.WEBHOOK_TEST, {"webhook_url": webhook_url}))

    def list_webhook_deliveries(self, limit: int = 25) -> ListWebhookDeliveriesResponse:
        return cast(ListWebhookDeliveriesResponse, self._request_json("GET", f"{Endpoints.WEBHOOK_DELIVERIES}?limit={max(1, min(100, int(limit)))}"))
