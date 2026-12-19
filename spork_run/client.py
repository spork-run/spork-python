from __future__ import annotations

import concurrent.futures
import email.utils
import json
import math
import mimetypes
import os
import random
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Any, BinaryIO, Callable, Iterable, Sequence, TypeVar, cast

from .constants import DEFAULT_BASE_URL, Endpoints
from .errors import BinaryResult, RawTextResult, SporkApiError, SporkTimeoutError, SporkTransportError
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

SDK_VERSION = "0.2.0"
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


FileInput = bytes | os.PathLike[str] | BinaryIO


def parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    stripped = value.strip()
    try:
        parsed = float(stripped)
        return parsed if math.isfinite(parsed) and parsed >= 0 else None
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(stripped)
        return max(0.0, dt.timestamp() - time.time())
    except Exception:
        return None


def resolve_file_input(
    file: FileInput,
    filename: str | None = None,
    content_type: str | None = None,
) -> tuple[bytes, str, str]:
    inferred_name = filename
    if isinstance(file, (bytes, bytearray, memoryview)):
        raw = bytes(file)
    elif isinstance(file, os.PathLike):
        path_str = os.fspath(file)
        if not inferred_name:
            inferred_name = os.path.basename(path_str)
        with open(path_str, "rb") as fh:
            raw = fh.read()
    elif hasattr(file, "read") and callable(file.read):
        if not inferred_name:
            file_name_attr = getattr(file, "name", None)
            if isinstance(file_name_attr, str) and file_name_attr:
                inferred_name = os.path.basename(file_name_attr)
        chunk = file.read()
        if not isinstance(chunk, (bytes, bytearray, memoryview)):
            raise TypeError("File object must be opened in binary mode ('rb').")
        raw = bytes(chunk)
    else:
        raise TypeError("file must be bytes, os.PathLike, or a binary file-like object.")

    final_name = inferred_name or "upload"
    final_ct = content_type
    if not final_ct:
        guessed, _ = mimetypes.guess_type(final_name)
        final_ct = guessed or "application/octet-stream"
    return raw, final_name, final_ct


def encode_multipart(
    file_field: str,
    file_bytes: bytes,
    filename: str,
    content_type: str = "application/octet-stream",
    fields: dict[str, Any] | None = None,
) -> tuple[str, bytes]:
    boundary = f"spork-{uuid.uuid4().hex}"
    safe_name = filename.replace('"', "").replace("\r", "").replace("\n", "") or "upload"
    safe_ct = content_type.replace("\r", "").replace("\n", "") or "application/octet-stream"
    parts: list[bytes] = []
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{file_field}"; filename="{safe_name}"\r\n'
        f"Content-Type: {safe_ct}\r\n\r\n".encode("utf-8")
        + file_bytes
        + b"\r\n"
    )
    if fields:
        for k, v in fields.items():
            if v is None:
                continue
            safe_k = str(k).replace('"', "").replace("\r", "").replace("\n", "")
            val = json.dumps(v) if isinstance(v, (dict, list)) else ("true" if v is True else "false" if v is False else str(v))
            parts.append(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{safe_k}"\r\n\r\n'
                f"{val}\r\n".encode("utf-8")
            )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return f"multipart/form-data; boundary={boundary}", b"".join(parts)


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


def decode_api_error(status: int, headers: dict[str, str], body: bytes) -> SporkApiError:
    retry_after = parse_retry_after(headers.get("retry-after"))
    raw_text = body.decode("utf-8", errors="replace")[:2000] if body else None
    try:
        parsed = json.loads(body.decode("utf-8")) if body else {}
        if not isinstance(parsed, dict):
            parsed = {}
    except Exception:
        parsed = {}
    return SporkApiError(
        status=status,
        code=str(parsed.get("error") or f"http_{status}"),
        message=str(parsed.get("message") or f"Spork API error (HTTP {status})"),
        request_id=headers.get("x-request-id"),
        details=parsed,
        retry_after_seconds=retry_after,
        raw_body=raw_text,
    )


def decode_json_response(status: int, headers: dict[str, str], body: bytes) -> dict[str, Any]:
    if status < 200 or status >= 300:
        raise decode_api_error(status, headers, body)
    try:
        parsed = json.loads(body.decode("utf-8")) if body else {}
        if not isinstance(parsed, dict):
            raise ValueError("non-object")
        return parsed
    except Exception:
        raise SporkApiError(
            status,
            "invalid_response",
            "Non-JSON response on 2xx status.",
            headers.get("x-request-id"),
            {},
            parse_retry_after(headers.get("retry-after")),
        )


def decode_binary_response(status: int, headers: dict[str, str], body: bytes) -> BinaryResult:
    if status < 200 or status >= 300:
        raise decode_api_error(status, headers, body)
    credits_raw = headers.get("x-credits-charged", "0")
    credits_charged = int(credits_raw) if credits_raw.isdigit() else 0
    return BinaryResult(
        data=body,
        content_type=headers.get("content-type", "application/octet-stream"),
        job_id=headers.get("x-job-id"),
        credits_charged=credits_charged,
        result_url=headers.get("x-result-url") or None,
    )


def decode_raw_text_response(status: int, headers: dict[str, str], body: bytes) -> RawTextResult:
    if status < 200 or status >= 300:
        raise decode_api_error(status, headers, body)
    credits_raw = headers.get("x-credits-charged", "0")
    credits_charged = int(credits_raw) if credits_raw.isdigit() else 0
    return RawTextResult(
        text=body.decode("utf-8", errors="replace"),
        content_type=headers.get("content-type", "text/plain; charset=utf-8"),
        job_id=headers.get("x-job-id"),
        credits_charged=credits_charged,
    )


class SporkClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 60.0,
        max_retries: int = 2,
        auto_idempotency_key: bool = False,
        opener: SyncOpener | None = None,
    ) -> None:
        resolved_key = (api_key if api_key is not None else os.environ.get("SPORK_API_KEY", "")).strip(" \t")
        if not resolved_key:
            raise ValueError("SporkClient requires api_key (or SPORK_API_KEY env var).")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in resolved_key):
            raise ValueError("SporkClient api_key must not contain control characters.")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in base_url):
            raise ValueError("SporkClient base_url must not contain control characters.")
        parsed = urllib.parse.urlparse(base_url.strip())
        if parsed.scheme not in ("https", "http") or not parsed.netloc:
            raise ValueError("SporkClient base_url must be a valid https:// or http:// URL.")
        self._api_key = resolved_key
        self._base_url = base_url.strip().rstrip("/")
        self._timeout = max(1.0, float(timeout))
        self._max_retries = max(0, min(5, int(max_retries)))
        self._auto_idempotency_key = bool(auto_idempotency_key)
        self._url_opener = urllib.request.build_opener(_NoRedirectHandler())
        self._opener = opener or self._default_open

    def __repr__(self) -> str:
        return f"SporkClient(base_url={self._base_url!r}, api_key='[REDACTED]')"

    def __enter__(self) -> SporkClient:
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def close(self) -> None:
        return None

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
        raw_body: bytes | None = None,
        content_type: str | None = None,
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
        attempts = (1 + self._max_retries) if can_retry else 1
        url = f"{self._base_url}{path}"

        status = 0
        resp_headers: dict[str, str] = {}
        body = b""
        for i in range(attempts):
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                status, resp_headers, body = self._opener(req, self._timeout)
            except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as exc:
                if not can_retry or i == attempts - 1:
                    if isinstance(exc, (TimeoutError, socket.timeout)) or (
                        isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, (TimeoutError, socket.timeout))
                    ):
                        raise SporkTimeoutError(f"Spork API request timed out after {self._timeout}s.") from exc
                    raise SporkTransportError(f"Spork API transport error: {exc}") from exc
                time.sleep(min(4.0, 0.3 * (2**i) + random.uniform(0.0, 0.4)))
                continue
            if not can_retry or i == attempts - 1 or status not in (429, 502, 503, 504):
                break
            retry_after = parse_retry_after(resp_headers.get("retry-after"))
            if retry_after is not None and retry_after > 30:
                break
            jitter = random.uniform(0.0, 0.4)
            delay = (retry_after + jitter) if (retry_after is not None and retry_after > 0) else min(4.0, 0.3 * (2**i) + jitter)
            time.sleep(delay)

        return status, resp_headers, body

    def _request_json(
        self, method: str, path: str, payload: dict[str, Any] | None = None, *, idempotency_key: str | None = None
    ) -> dict[str, Any]:
        status, headers, body = self._execute(method, path, payload, accept="application/json", idempotency_key=idempotency_key)
        return decode_json_response(status, headers, body)

    def _request_binary(
        self, method: str, path: str, payload: dict[str, Any] | None = None, *, idempotency_key: str | None = None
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
        return_exceptions: bool = False,
    ) -> list[Any]:
        item_list = list(items)
        if not item_list:
            return []
        max_workers = max(1, min(int(concurrency), len(item_list)))
        if return_exceptions:
            def safe_worker(item: TItem) -> Any:
                try:
                    return worker(item)
                except Exception as exc:
                    return exc

            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
                return list(pool.map(safe_worker, item_list))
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

    def remove_background_file(
        self, file: FileInput, filename: str | None = None, *, content_type: str | None = None, idempotency_key: str | None = None, **params: Any
    ) -> RemoveBackgroundResponse:
        raw_bytes, name, mime = resolve_file_input(file, filename, content_type)
        ct, body = encode_multipart("image_file", raw_bytes, name, mime, {**params, "response": "json"})
        status, headers, raw = self._execute("POST", Endpoints.BG_REMOVE, raw_body=body, content_type=ct, accept="application/json", idempotency_key=idempotency_key)
        return cast(RemoveBackgroundResponse, decode_json_response(status, headers, raw))

    def remove_background_file_binary(
        self, file: FileInput, filename: str | None = None, *, content_type: str | None = None, idempotency_key: str | None = None, **params: Any
    ) -> BinaryResult:
        raw_bytes, name, mime = resolve_file_input(file, filename, content_type)
        ct, body = encode_multipart("image_file", raw_bytes, name, mime, {**params, "response": "binary"})
        status, headers, raw = self._execute("POST", Endpoints.BG_REMOVE, raw_body=body, content_type=ct, accept="application/octet-stream, image/*", idempotency_key=idempotency_key)
        return decode_binary_response(status, headers, raw)

    def image_transform(self, *, idempotency_key: str | None = None, **params: Any) -> TransformImageResponse:
        return cast(TransformImageResponse, self._request_json("POST", Endpoints.IMAGE, {**params, "response": "json"}, idempotency_key=idempotency_key))

    def image_transform_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return self._request_binary("POST", Endpoints.IMAGE, {**params, "response": "binary"}, idempotency_key=idempotency_key)

    def image_transform_file(
        self, file: FileInput, filename: str | None = None, *, content_type: str | None = None, idempotency_key: str | None = None, **params: Any
    ) -> TransformImageResponse:
        raw_bytes, name, mime = resolve_file_input(file, filename, content_type)
        ct, body = encode_multipart("image_file", raw_bytes, name, mime, {**params, "response": "json"})
        status, headers, raw = self._execute("POST", Endpoints.IMAGE, raw_body=body, content_type=ct, accept="application/json", idempotency_key=idempotency_key)
        return cast(TransformImageResponse, decode_json_response(status, headers, raw))

    def image_transform_file_binary(
        self, file: FileInput, filename: str | None = None, *, content_type: str | None = None, idempotency_key: str | None = None, **params: Any
    ) -> BinaryResult:
        raw_bytes, name, mime = resolve_file_input(file, filename, content_type)
        ct, body = encode_multipart("image_file", raw_bytes, name, mime, {**params, "response": "binary"})
        status, headers, raw = self._execute("POST", Endpoints.IMAGE, raw_body=body, content_type=ct, accept="application/octet-stream, image/*", idempotency_key=idempotency_key)
        return decode_binary_response(status, headers, raw)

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
        return cast(TranscribeAudioResponse, self._request_json("POST", Endpoints.TRANSCRIBE, {**params, "response": "json"}, idempotency_key=idempotency_key))

    def transcribe_raw(self, *, idempotency_key: str | None = None, **params: Any) -> RawTextResult:
        status, headers, raw = self._execute(
            "POST", Endpoints.TRANSCRIBE, {**params, "response": "raw"}, accept="text/plain, text/vtt, application/x-subrip", idempotency_key=idempotency_key
        )
        return decode_raw_text_response(status, headers, raw)

    def transcribe_file(
        self, file: FileInput, filename: str | None = None, *, content_type: str | None = None, idempotency_key: str | None = None, **params: Any
    ) -> TranscribeAudioResponse:
        raw_bytes, name, mime = resolve_file_input(file, filename, content_type)
        ct, body = encode_multipart("file", raw_bytes, name, mime, {**params, "response": "json"})
        status, headers, raw = self._execute("POST", Endpoints.TRANSCRIBE, raw_body=body, content_type=ct, accept="application/json", idempotency_key=idempotency_key)
        return cast(TranscribeAudioResponse, decode_json_response(status, headers, raw))

    def transcribe_file_raw(
        self, file: FileInput, filename: str | None = None, *, content_type: str | None = None, idempotency_key: str | None = None, **params: Any
    ) -> RawTextResult:
        raw_bytes, name, mime = resolve_file_input(file, filename, content_type)
        ct, body = encode_multipart("file", raw_bytes, name, mime, {**params, "response": "raw"})
        status, headers, raw = self._execute(
            "POST", Endpoints.TRANSCRIBE, raw_body=body, content_type=ct, accept="text/plain, text/vtt, application/x-subrip", idempotency_key=idempotency_key
        )
        return decode_raw_text_response(status, headers, raw)

    def generate_image(self, *, idempotency_key: str | None = None, **params: Any) -> GenerateImageResponse:
        return cast(GenerateImageResponse, self._request_json("POST", Endpoints.IMAGE_GENERATE, {**params, "response": "json"}, idempotency_key=idempotency_key))

    def generate_image_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return self._request_binary("POST", Endpoints.IMAGE_GENERATE, {**params, "response": "binary"}, idempotency_key=idempotency_key)

    def get_webhook_secret(self) -> WebhookSecretResponse:
        return cast(WebhookSecretResponse, self._request_json("GET", Endpoints.WEBHOOK_SECRET))

    def rotate_webhook_secret(self) -> RotateWebhookSecretResponse:
        return cast(RotateWebhookSecretResponse, self._request_json("POST", Endpoints.WEBHOOK_SECRET_ROTATE, {}))

    def test_webhook(self, webhook_url: str, *, webhook_format: str | None = None) -> TestWebhookResponse:
        payload: dict[str, Any] = {"webhook_url": webhook_url}
        if webhook_format:
            payload["webhook_format"] = webhook_format
        return cast(TestWebhookResponse, self._request_json("POST", Endpoints.WEBHOOK_TEST, payload))

    def list_webhook_deliveries(self, limit: int = 25) -> ListWebhookDeliveriesResponse:
        return cast(ListWebhookDeliveriesResponse, self._request_json("GET", f"{Endpoints.WEBHOOK_DELIVERIES}?limit={max(1, min(100, int(limit)))}"))
