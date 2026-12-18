from __future__ import annotations

import hashlib
import hmac
import re
import time

_HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def verify_webhook_signature(
    raw_body: str | bytes,
    signature_header: str | None,
    webhook_secret: str,
    tolerance_seconds: int = 300,
    now_sec: int | None = None,
) -> bool:
    """Verify an X-Spork-Signature header (`t=<unix>,v1=<hex>`) in constant time."""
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
