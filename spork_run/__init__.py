"""Official zero-dependency Python SDK for Spork API (`spork-run`)."""

from .client import (
    SDK_VERSION,
    AsyncSporkClient,
    BinaryResult,
    SporkApiError,
    SporkClient,
    verify_spork_webhook_signature,
    verify_webhook_signature,
)

__all__ = [
    "SDK_VERSION",
    "AsyncSporkClient",
    "BinaryResult",
    "SporkApiError",
    "SporkClient",
    "verify_spork_webhook_signature",
    "verify_webhook_signature",
]
__version__ = SDK_VERSION
