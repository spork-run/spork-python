from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import time
from collections.abc import Iterable, Mapping
from typing import Any, Protocol, Union

from .errors import SporkError

WEBHOOK_ID_HEADER = "webhook-id"
WEBHOOK_TIMESTAMP_HEADER = "webhook-timestamp"
WEBHOOK_SIGNATURE_HEADER = "webhook-signature"
_B64_RE = re.compile(r"^[A-Za-z0-9+/]+={0,2}$")
_INVALID_WEBHOOK_ID_RE = re.compile(r"[\x00-\x20\x7f]")
_MAX_WEBHOOK_ID_LENGTH = 256
_MAX_SIGNATURE_HEADER_LENGTH = 4096


class _HeaderItems(Protocol):
    def items(self) -> Iterable[tuple[str, str]]: ...


#: Any header container with ``.items()``: dict, Starlette/FastAPI, Django ``request.headers`` or
#: ``request.META``, aiohttp, and Flask/Werkzeug ``request.headers`` (which is not a ``Mapping``).
HeadersLike = Union[Mapping[str, str], _HeaderItems]


def _get_header(headers: HeadersLike | None, name: str) -> str:
    if not headers:
        return ""
    items = getattr(headers, "items", None)
    if not callable(items):
        return ""
    target = name.lower()
    wsgi_target = f"http_{target.replace('-', '_')}"
    for k, v in items():
        if isinstance(k, str):
            norm = k.lower()
            if (norm == target or norm == wsgi_target) and isinstance(v, str):
                return v.strip()
    return ""


def _decode_b64_strict(value: str) -> bytes | None:
    if not value or len(value) % 4 != 0 or not _B64_RE.match(value):
        return None
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return None


def _decode_webhook_secret(webhook_secret: str) -> bytes:
    if webhook_secret.startswith("whsec_"):
        raw = webhook_secret[6:]
        decoded = _decode_b64_strict(raw)
        if decoded:
            return decoded
    return webhook_secret.encode("utf-8")


def verify_webhook_signature(
    raw_body: str | bytes,
    headers: HeadersLike | None,
    webhook_secret: str | None,
    tolerance_seconds: int = 300,
    now_sec: int | None = None,
) -> bool:
    """Verify Standard Webhooks headers (`webhook-id`, `webhook-timestamp`, `webhook-signature`) in constant time."""
    if (
        not headers
        or not webhook_secret
        or isinstance(tolerance_seconds, bool)
        or not isinstance(tolerance_seconds, int)
        or tolerance_seconds < 0
    ):
        return False
    if now_sec is not None and (isinstance(now_sec, bool) or not isinstance(now_sec, int)):
        return False

    webhook_id = _get_header(headers, WEBHOOK_ID_HEADER)
    webhook_ts = _get_header(headers, WEBHOOK_TIMESTAMP_HEADER)
    webhook_sig = _get_header(headers, WEBHOOK_SIGNATURE_HEADER)
    if (
        not webhook_id
        or not webhook_ts
        or not webhook_sig
        or len(webhook_id) > _MAX_WEBHOOK_ID_LENGTH
        or _INVALID_WEBHOOK_ID_RE.search(webhook_id)
        or len(webhook_sig) > _MAX_SIGNATURE_HEADER_LENGTH
    ):
        return False

    if not (webhook_ts.isascii() and webhook_ts.isdigit()):
        return False
    ts = int(webhook_ts)
    if ts <= 0:
        return False

    current = int(time.time()) if now_sec is None else now_sec
    if abs(current - ts) > tolerance_seconds:
        return False

    signatures: list[bytes] = []
    for part in webhook_sig.split():
        if "," not in part:
            continue
        version, b64_sig = part.split(",", 1)
        if version != "v1":
            continue
        decoded = _decode_b64_strict(b64_sig)
        if decoded is not None and len(decoded) == 32:
            signatures.append(decoded)
            if len(signatures) >= 5:
                break

    if not signatures:
        return False

    body_bytes = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
    signed_payload = f"{webhook_id}.{webhook_ts}.".encode("utf-8") + body_bytes
    expected = hmac.new(_decode_webhook_secret(webhook_secret), signed_payload, hashlib.sha256).digest()
    return any(hmac.compare_digest(sig, expected) for sig in signatures)


def construct_webhook_event(
    raw_body: str | bytes,
    headers: HeadersLike | None,
    webhook_secret: str | None,
    tolerance_seconds: int = 300,
    now_sec: int | None = None,
) -> dict[str, Any]:
    """Verify Standard Webhooks headers and parse the JSON webhook payload."""
    if not verify_webhook_signature(raw_body, headers, webhook_secret, tolerance_seconds, now_sec):
        raise SporkError("Invalid or expired Standard Webhooks signature.")
    try:
        text = raw_body.decode("utf-8") if isinstance(raw_body, bytes) else raw_body
        parsed = json.loads(text)
        if not isinstance(parsed, dict):
            raise ValueError("non-object")
        return parsed
    except Exception as exc:
        raise SporkError("Webhook payload is not a valid JSON object.") from exc
