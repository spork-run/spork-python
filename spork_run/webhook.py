from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
from typing import Any

from .errors import SporkError

WEBHOOK_SIGNATURE_HEADER = "X-Spork-Signature"
_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def verify_webhook_signature(
    raw_body: str | bytes,
    signature_header: str | None,
    webhook_secret: str | None,
    tolerance_seconds: int = 300,
    now_sec: int | None = None,
) -> bool:
    """Verify an X-Spork-Signature header (`t=<unix>,v1=<hex>`) in constant time."""
    if not signature_header or not webhook_secret or tolerance_seconds < 0:
        return False

    ts: int | None = None
    signatures: list[str] = []
    for part in signature_header.split(","):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        k, v = k.strip(), v.strip()
        if k == "t":
            if ts is not None or not (v.isascii() and v.isdigit()):
                return False
            parsed = int(v)
            if parsed <= 0:
                return False
            ts = parsed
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


def construct_webhook_event(
    raw_body: str | bytes,
    signature_header: str | None,
    webhook_secret: str | None,
    tolerance_seconds: int = 300,
    now_sec: int | None = None,
) -> dict[str, Any]:
    """Verify X-Spork-Signature and parse the JSON webhook payload."""
    if not verify_webhook_signature(raw_body, signature_header, webhook_secret, tolerance_seconds, now_sec):
        raise SporkError("Invalid or expired X-Spork-Signature header.")
    try:
        text = raw_body.decode("utf-8") if isinstance(raw_body, bytes) else raw_body
        parsed = json.loads(text)
        if not isinstance(parsed, dict):
            raise ValueError("non-object")
        return parsed
    except Exception as exc:
        raise SporkError("Webhook payload is not a valid JSON object.") from exc
