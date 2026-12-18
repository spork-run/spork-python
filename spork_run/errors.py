from __future__ import annotations

from dataclasses import dataclass
from typing import Any


class SporkApiError(Exception):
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

    @property
    def is_retryable(self) -> bool:
        return self.status in (429, 502, 503, 504)

    @property
    def is_rate_limited(self) -> bool:
        return self.status == 429

    @property
    def is_insufficient_credits(self) -> bool:
        return self.status == 402


@dataclass(frozen=True)
class BinaryResult:
    data: bytes
    content_type: str
    job_id: str | None
    credits_charged: int
    result_url: str | None


@dataclass(frozen=True)
class RawTextResult:
    text: str
    content_type: str
    job_id: str | None
    credits_charged: int
