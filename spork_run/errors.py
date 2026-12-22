from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class SporkError(Exception):
    """Base exception for all Spork SDK errors."""


class SporkTransportError(SporkError):
    """Raised on network or HTTP transport failures."""


class SporkTimeoutError(SporkTransportError):
    """Raised when a Spork API request times out."""


class SporkApiError(SporkError):
    """Non-2xx response from the API. ``code`` is the machine-readable ``error`` field of the body."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        request_id: str | None = None,
        details: dict[str, Any] | None = None,
        retry_after_seconds: float | None = None,
        raw_body: str | None = None,
    ) -> None:
        super().__init__(f"[{status} {code}] {message}")
        self.status = status
        self.code = code
        self.message = message
        self.request_id = request_id
        self.details = details or {}
        self.retry_after_seconds = retry_after_seconds
        self.raw_body = raw_body

    @property
    def is_retryable(self) -> bool:
        return self.status in (429, 500, 502, 503, 504)

    @property
    def is_rate_limited(self) -> bool:
        return self.status == 429

    @property
    def is_insufficient_credits(self) -> bool:
        return self.status == 402


@dataclass(frozen=True)
class BinaryResult:
    """Raw bytes from a ``*_binary`` call plus the billing headers the API sends with them."""

    data: bytes
    content_type: str
    job_id: str | None
    credits_charged: int
    result_url: str | None
    #: ``X-Credits-Remaining``: spendable balance after this call (``None`` if the header is absent).
    credits_remaining: int | None = None
    #: ``True`` when the API replayed a stored result for a reused ``Idempotency-Key`` (no new charge).
    idempotent_replay: bool = False
    #: ``True`` when the page was still loading at the wait limit (``X-Partial-Load``).
    partial_load: bool = False


@dataclass(frozen=True)
class RawTextResult:
    """Plain text / SRT / VTT body from a ``transcribe*_raw`` call plus its billing headers."""

    text: str
    content_type: str
    job_id: str | None
    credits_charged: int
    result_url: str | None = None
    credits_remaining: int | None = None
    idempotent_replay: bool = False
