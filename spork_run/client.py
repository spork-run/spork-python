"""
Official zero-dependency Python SDK for Spork API (`spork-run`).

Uses only Python 3.10+ stdlib (`urllib.request`, `asyncio`, `concurrent.futures`, `hmac`, `hashlib`, `json`)
so it runs cleanly in serverless functions, FastAPI, LangChain, CrewAI, n8n Python nodes, and worker queues.
Supports pluggable custom HTTP transports (sync `opener` or async `transport`).
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import hmac
import json
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Iterable, Sequence, TypeVar

SDK_VERSION = "0.1.0"
_SDK_HEADER = f"spork-python/{SDK_VERSION}"
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_IDEMPOTENT_TOOL_PATHS = frozenset(
    {
        "/v1/bg-remove",
        "/v1/image",
        "/v1/pdf",
        "/v1/screenshot",
        "/v1/markdown",
        "/v1/extract",
        "/v1/transcribe",
        "/v1/image-generate",
    }
)

TItem = TypeVar("TItem")
TOut = TypeVar("TOut")

SyncOpener = Callable[[urllib.request.Request, float], tuple[int, dict[str, str], bytes]]
AsyncTransport = Callable[
    [str, str, dict[str, str], bytes | None, float],
    Awaitable[tuple[int, dict[str, str], bytes]],
]


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse automatic 3xx redirects so Authorization Bearer keys never leak cross-origin."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


class SporkApiError(Exception):
    """Structured error raised on non-2xx responses from Spork API."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        request_id: str | None = None,
        details: dict[str, Any] | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(f"[{status} {code}] {message}")
        self.status = status
        self.code = code
        self.message = message
        self.request_id = request_id
        self.details = details or {}
        self.retry_after_seconds = retry_after_seconds


@dataclass(frozen=True)
class BinaryResult:
    """Raw binary file response returned by binary endpoints and `/v1/jobs/:id/download`."""

    data: bytes
    content_type: str
    job_id: str | None
    credits_charged: int
    result_url: str | None


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        parsed = float(value.strip())
        return parsed if parsed >= 0 else None
    except ValueError:
        return None


def verify_webhook_signature(
    raw_body: str | bytes,
    signature_header: str | None,
    webhook_secret: str,
    tolerance_seconds: int = 300,
    now_sec: int | None = None,
) -> bool:
    """Verify an incoming `X-Spork-Signature: t=<unix>,v1=<hex>` header in constant time."""
    if not signature_header or not webhook_secret:
        return False

    ts: int | None = None
    signatures: list[str] = []
    for part in signature_header.split(","):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k, v = k.strip(), v.strip()
        if k == "t" and v.isdigit():
            ts = int(v)
        elif k == "v1" and _HEX64_RE.match(v) and len(signatures) < 5:
            signatures.append(v.lower())

    if ts is None or not signatures:
        return False

    current = int(time.time()) if now_sec is None else now_sec
    if abs(current - ts) > tolerance_seconds:
        return False

    body_bytes = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
    signed_payload = f"{ts}.".encode("utf-8") + body_bytes
    expected = hmac.new(webhook_secret.encode("utf-8"), signed_payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(sig, expected) for sig in signatures)


verify_spork_webhook_signature = verify_webhook_signature


def _build_jobs_path(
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
    return f"/v1/jobs?{urllib.parse.urlencode(params)}"


def _decode_json_response(status: int, headers: dict[str, str], body: bytes) -> dict[str, Any]:
    req_id = headers.get("x-request-id")
    retry_after = _parse_retry_after(headers.get("retry-after"))
    try:
        parsed = json.loads(body.decode("utf-8")) if body else {}
        if not isinstance(parsed, dict):
            raise ValueError("non-object")
    except Exception:
        if 200 <= status < 300:
            raise SporkApiError(status, "invalid_response", "Spork API returned non-JSON 2xx response.", req_id, {}, retry_after)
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


def _decode_binary_response(status: int, headers: dict[str, str], body: bytes) -> BinaryResult:
    if status < 200 or status >= 300:
        retry_after = _parse_retry_after(headers.get("retry-after"))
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
    """Synchronous zero-dependency Spork API client with safe idempotent retries and bounded batching."""

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.spork.run",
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
        if not idempotency_key and self._auto_idempotency_key and method == "POST" and clean_path in _IDEMPOTENT_TOOL_PATHS:
            idempotency_key = self.new_idempotency_key()

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": accept,
            "User-Agent": _SDK_HEADER,
            "X-Spork-SDK": _SDK_HEADER,
        }
        data: bytes | None = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key

        can_retry = method == "GET" or (bool(idempotency_key) and clean_path in _IDEMPOTENT_TOOL_PATHS)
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
            retry_after = _parse_retry_after(resp_headers.get("retry-after"))
            if status == 429 and retry_after is not None and retry_after > 30:
                break
            jitter = random.uniform(0.0, 0.4)
            if retry_after is not None and retry_after > 0:
                delay = min(15.0, retry_after + jitter)
            else:
                delay = min(4.0, 0.3 * (2**i) + jitter)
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
        return _decode_json_response(status, headers, body)

    def _request_binary(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        idempotency_key: str | None = None,
    ) -> BinaryResult:
        status, headers, body = self._execute(
            method,
            path,
            payload,
            accept="application/octet-stream, image/*, application/pdf",
            idempotency_key=idempotency_key,
        )
        return _decode_binary_response(status, headers, body)

    def batch(
        self,
        items: Sequence[TItem] | Iterable[TItem],
        worker: Callable[[TItem], TOut],
        *,
        concurrency: int = 8,
    ) -> list[TOut]:
        """Run `worker(item)` across `items` with bounded thread concurrency, preserving input order."""
        item_list = list(items)
        if not item_list:
            return []
        max_workers = max(1, min(int(concurrency), len(item_list)))
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
            return list(pool.map(worker, item_list))

    # --- 0-Credit Inspection & Job Lifecycle ---
    def get_balance(self) -> dict[str, Any]:
        return self._request_json("GET", "/v1/balance")

    def estimate_cost(self, **params: Any) -> dict[str, Any]:
        return self._request_json("POST", "/v1/estimate", params)

    def list_jobs(
        self,
        limit: int = 25,
        *,
        tool: str | None = None,
        status: str | None = None,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        return self._request_json("GET", _build_jobs_path(limit=limit, tool=tool, status=status, cursor=cursor))

    def get_job(self, job_id: str) -> dict[str, Any]:
        return self._request_json("GET", f"/v1/jobs/{urllib.parse.quote(job_id, safe='')}")

    def delete_job(self, job_id: str) -> dict[str, Any]:
        return self._request_json("DELETE", f"/v1/jobs/{urllib.parse.quote(job_id, safe='')}")

    def download_job(self, job_id: str) -> BinaryResult:
        return self._request_binary("GET", f"/v1/jobs/{urllib.parse.quote(job_id, safe='')}/download")

    def get_usage(self, days: int = 30) -> dict[str, Any]:
        return self._request_json("GET", f"/v1/usage?days={max(1, min(30, int(days)))}")

    def get_billing_packs(self) -> dict[str, Any]:
        return self._request_json("GET", "/v1/billing/packs")

    # --- Paid Media & Web Tools ---
    def remove_background(self, *, idempotency_key: str | None = None, **params: Any) -> dict[str, Any]:
        return self._request_json("POST", "/v1/bg-remove", {**params, "response": "json"}, idempotency_key=idempotency_key)

    def remove_background_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return self._request_binary("POST", "/v1/bg-remove", {**params, "response": "binary"}, idempotency_key=idempotency_key)

    def image_transform(self, *, idempotency_key: str | None = None, **params: Any) -> dict[str, Any]:
        return self._request_json("POST", "/v1/image", {**params, "response": "json"}, idempotency_key=idempotency_key)

    def image_transform_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return self._request_binary("POST", "/v1/image", {**params, "response": "binary"}, idempotency_key=idempotency_key)

    def html_to_pdf(self, *, idempotency_key: str | None = None, **params: Any) -> dict[str, Any]:
        return self._request_json("POST", "/v1/pdf", {**params, "response": "json"}, idempotency_key=idempotency_key)

    def html_to_pdf_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return self._request_binary("POST", "/v1/pdf", {**params, "response": "binary"}, idempotency_key=idempotency_key)

    def screenshot(self, *, idempotency_key: str | None = None, **params: Any) -> dict[str, Any]:
        return self._request_json("POST", "/v1/screenshot", {**params, "response": "json"}, idempotency_key=idempotency_key)

    def screenshot_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return self._request_binary("POST", "/v1/screenshot", {**params, "response": "binary"}, idempotency_key=idempotency_key)

    def url_to_markdown(
        self, url: str, *, webhook_url: str | None = None, idempotency_key: str | None = None, **params: Any
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"url": url, **params}
        if webhook_url:
            payload["webhook_url"] = webhook_url
        return self._request_json("POST", "/v1/markdown", payload, idempotency_key=idempotency_key)

    def url_to_json(self, *, idempotency_key: str | None = None, **params: Any) -> dict[str, Any]:
        return self._request_json("POST", "/v1/extract", params, idempotency_key=idempotency_key)

    def transcribe(self, *, idempotency_key: str | None = None, **params: Any) -> dict[str, Any]:
        return self._request_json("POST", "/v1/transcribe", params, idempotency_key=idempotency_key)

    def generate_image(self, *, idempotency_key: str | None = None, **params: Any) -> dict[str, Any]:
        return self._request_json("POST", "/v1/image-generate", {**params, "response": "json"}, idempotency_key=idempotency_key)

    def generate_image_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return self._request_binary("POST", "/v1/image-generate", {**params, "response": "binary"}, idempotency_key=idempotency_key)

    # --- Webhooks ---
    def get_webhook_secret(self) -> dict[str, Any]:
        return self._request_json("GET", "/v1/webhooks/secret")

    def rotate_webhook_secret(self) -> dict[str, Any]:
        return self._request_json("POST", "/v1/webhooks/secret/rotate", {})

    def test_webhook(self, webhook_url: str) -> dict[str, Any]:
        return self._request_json("POST", "/v1/webhooks/test", {"webhook_url": webhook_url})

    def list_webhook_deliveries(self, limit: int = 25) -> dict[str, Any]:
        return self._request_json("GET", f"/v1/webhooks/deliveries?limit={max(1, min(100, int(limit)))}")


class AsyncSporkClient:
    """
    Asyncio Spork API client with zero required dependencies.

    By default runs stdlib HTTP calls on a worker thread via `asyncio.to_thread`.
    Pass `transport=` to drop in your own async HTTP client (e.g., `httpx.AsyncClient` or `aiohttp`).
    """

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.spork.run",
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

    async def _execute(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        *,
        accept: str = "application/json",
        idempotency_key: str | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        if self._transport is None:
            return await asyncio.to_thread(
                self._sync._execute,
                method,
                path,
                payload,
                accept=accept,
                idempotency_key=idempotency_key,
            )

        clean_path = path.split("?", 1)[0]
        if not idempotency_key and self._sync._auto_idempotency_key and method == "POST" and clean_path in _IDEMPOTENT_TOOL_PATHS:
            idempotency_key = SporkClient.new_idempotency_key()

        headers = {
            "Authorization": f"Bearer {self._sync._api_key}",
            "Accept": accept,
            "User-Agent": _SDK_HEADER,
            "X-Spork-SDK": _SDK_HEADER,
        }
        data: bytes | None = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode("utf-8")
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key

        can_retry = method == "GET" or (bool(idempotency_key) and clean_path in _IDEMPOTENT_TOOL_PATHS)
        attempts = (1 + self._sync._max_retries) if can_retry else 1
        url = f"{self._sync._base_url}{path}"

        status = 0
        resp_headers: dict[str, str] = {}
        body = b""
        for i in range(attempts):
            try:
                status, raw_headers, body = await self._transport(method, url, headers, data, self._sync._timeout)
                resp_headers = {k.lower(): v for k, v in raw_headers.items()}
            except (TimeoutError, OSError):
                if not can_retry or i == attempts - 1:
                    raise
                await asyncio.sleep(min(4.0, 0.3 * (2**i)))
                continue
            if not can_retry or i == attempts - 1 or status not in (429, 502, 503):
                break
            retry_after = _parse_retry_after(resp_headers.get("retry-after"))
            if status == 429 and retry_after is not None and retry_after > 30:
                break
            jitter = random.uniform(0.0, 0.4)
            delay = min(15.0, retry_after + jitter) if (retry_after is not None and retry_after > 0) else min(4.0, 0.3 * (2**i) + jitter)
            await asyncio.sleep(delay)

        return status, resp_headers, body

    async def _request_json(
        self, method: str, path: str, payload: dict[str, Any] | None = None, *, idempotency_key: str | None = None
    ) -> dict[str, Any]:
        status, headers, body = await self._execute(method, path, payload, accept="application/json", idempotency_key=idempotency_key)
        return _decode_json_response(status, headers, body)

    async def _request_binary(
        self, method: str, path: str, payload: dict[str, Any] | None = None, *, idempotency_key: str | None = None
    ) -> BinaryResult:
        status, headers, body = await self._execute(
            method, path, payload, accept="application/octet-stream, image/*, application/pdf", idempotency_key=idempotency_key
        )
        return _decode_binary_response(status, headers, body)

    async def batch(
        self,
        items: Sequence[TItem] | Iterable[TItem],
        worker: Callable[[TItem], Awaitable[TOut]],
        *,
        concurrency: int = 8,
    ) -> list[TOut]:
        """Run an async worker across `items` with an `asyncio.Semaphore` concurrency cap, preserving order."""
        item_list = list(items)
        sem = asyncio.Semaphore(max(1, int(concurrency)))

        async def run_one(item: TItem) -> TOut:
            async with sem:
                return await worker(item)

        return list(await asyncio.gather(*(run_one(item) for item in item_list)))

    async def get_balance(self) -> dict[str, Any]:
        return await self._request_json("GET", "/v1/balance")

    async def estimate_cost(self, **params: Any) -> dict[str, Any]:
        return await self._request_json("POST", "/v1/estimate", params)

    async def list_jobs(
        self, limit: int = 25, *, tool: str | None = None, status: str | None = None, cursor: str | None = None
    ) -> dict[str, Any]:
        return await self._request_json("GET", _build_jobs_path(limit=limit, tool=tool, status=status, cursor=cursor))

    async def get_job(self, job_id: str) -> dict[str, Any]:
        return await self._request_json("GET", f"/v1/jobs/{urllib.parse.quote(job_id, safe='')}")

    async def delete_job(self, job_id: str) -> dict[str, Any]:
        return await self._request_json("DELETE", f"/v1/jobs/{urllib.parse.quote(job_id, safe='')}")

    async def download_job(self, job_id: str) -> BinaryResult:
        return await self._request_binary("GET", f"/v1/jobs/{urllib.parse.quote(job_id, safe='')}/download")

    async def get_usage(self, days: int = 30) -> dict[str, Any]:
        return await self._request_json("GET", f"/v1/usage?days={max(1, min(30, int(days)))}")

    async def get_billing_packs(self) -> dict[str, Any]:
        return await self._request_json("GET", "/v1/billing/packs")

    async def remove_background(self, *, idempotency_key: str | None = None, **params: Any) -> dict[str, Any]:
        return await self._request_json("POST", "/v1/bg-remove", {**params, "response": "json"}, idempotency_key=idempotency_key)

    async def remove_background_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return await self._request_binary("POST", "/v1/bg-remove", {**params, "response": "binary"}, idempotency_key=idempotency_key)

    async def image_transform(self, *, idempotency_key: str | None = None, **params: Any) -> dict[str, Any]:
        return await self._request_json("POST", "/v1/image", {**params, "response": "json"}, idempotency_key=idempotency_key)

    async def image_transform_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return await self._request_binary("POST", "/v1/image", {**params, "response": "binary"}, idempotency_key=idempotency_key)

    async def html_to_pdf(self, *, idempotency_key: str | None = None, **params: Any) -> dict[str, Any]:
        return await self._request_json("POST", "/v1/pdf", {**params, "response": "json"}, idempotency_key=idempotency_key)

    async def html_to_pdf_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return await self._request_binary("POST", "/v1/pdf", {**params, "response": "binary"}, idempotency_key=idempotency_key)

    async def screenshot(self, *, idempotency_key: str | None = None, **params: Any) -> dict[str, Any]:
        return await self._request_json("POST", "/v1/screenshot", {**params, "response": "json"}, idempotency_key=idempotency_key)

    async def screenshot_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return await self._request_binary("POST", "/v1/screenshot", {**params, "response": "binary"}, idempotency_key=idempotency_key)

    async def url_to_markdown(
        self, url: str, *, webhook_url: str | None = None, idempotency_key: str | None = None, **params: Any
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"url": url, **params}
        if webhook_url:
            payload["webhook_url"] = webhook_url
        return await self._request_json("POST", "/v1/markdown", payload, idempotency_key=idempotency_key)

    async def url_to_json(self, *, idempotency_key: str | None = None, **params: Any) -> dict[str, Any]:
        return await self._request_json("POST", "/v1/extract", params, idempotency_key=idempotency_key)

    async def transcribe(self, *, idempotency_key: str | None = None, **params: Any) -> dict[str, Any]:
        return await self._request_json("POST", "/v1/transcribe", params, idempotency_key=idempotency_key)

    async def generate_image(self, *, idempotency_key: str | None = None, **params: Any) -> dict[str, Any]:
        return await self._request_json("POST", "/v1/image-generate", {**params, "response": "json"}, idempotency_key=idempotency_key)

    async def generate_image_binary(self, *, idempotency_key: str | None = None, **params: Any) -> BinaryResult:
        return await self._request_binary("POST", "/v1/image-generate", {**params, "response": "binary"}, idempotency_key=idempotency_key)

    async def get_webhook_secret(self) -> dict[str, Any]:
        return await self._request_json("GET", "/v1/webhooks/secret")

    async def rotate_webhook_secret(self) -> dict[str, Any]:
        return await self._request_json("POST", "/v1/webhooks/secret/rotate", {})

    async def test_webhook(self, webhook_url: str) -> dict[str, Any]:
        return await self._request_json("POST", "/v1/webhooks/test", {"webhook_url": webhook_url})

    async def list_webhook_deliveries(self, limit: int = 25) -> dict[str, Any]:
        return await self._request_json("GET", f"/v1/webhooks/deliveries?limit={max(1, min(100, int(limit)))}")
