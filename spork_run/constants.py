"""Generated from OpenAPI 0.8.0 (071b9ec9fb9e). Do not edit manually."""

from __future__ import annotations

from typing import Final, Literal

API_VERSION: Final[str] = "0.8.0"
DEFAULT_BASE_URL: Final[str] = "https://api.spork.run"

class Endpoints:
    BALANCE: Final[str] = "/v1/balance"
    ESTIMATE: Final[str] = "/v1/estimate"
    JOBS: Final[str] = "/v1/jobs"
    USAGE: Final[str] = "/v1/usage"
    BILLING_PACKS: Final[str] = "/v1/billing/packs"
    BILLING_SUBSCRIPTIONS: Final[str] = "/v1/billing/subscriptions"
    BILLING_CHECKOUT: Final[str] = "/v1/billing/checkout"
    BILLING_PORTAL: Final[str] = "/v1/billing/portal"
    BG_REMOVE: Final[str] = "/v1/bg-remove"
    IMAGE: Final[str] = "/v1/image"
    PDF: Final[str] = "/v1/pdf"
    SCREENSHOT: Final[str] = "/v1/screenshot"
    MARKDOWN: Final[str] = "/v1/markdown"
    EXTRACT: Final[str] = "/v1/extract"
    TRANSCRIBE: Final[str] = "/v1/transcribe"
    IMAGE_GENERATE: Final[str] = "/v1/image-generate"
    WEBHOOK_SECRET: Final[str] = "/v1/webhooks/secret"
    WEBHOOK_SECRET_ROTATE: Final[str] = "/v1/webhooks/secret/rotate"
    WEBHOOK_TEST: Final[str] = "/v1/webhooks/test"
    WEBHOOK_DELIVERIES: Final[str] = "/v1/webhooks/deliveries"

class Tool:
    BG_REMOVE: Final[str] = "bg_remove"
    IMAGE_TRANSFORM: Final[str] = "image_transform"
    HTML_TO_PDF: Final[str] = "html_to_pdf"
    SCREENSHOT: Final[str] = "screenshot"
    URL_TO_MARKDOWN: Final[str] = "url_to_markdown"
    URL_TO_JSON: Final[str] = "url_to_json"
    TRANSCRIBE: Final[str] = "transcribe"
    IMAGE_GENERATE: Final[str] = "image_generate"

ToolLiteral = Literal["bg_remove", "image_transform", "html_to_pdf", "screenshot", "url_to_markdown", "url_to_json", "transcribe", "image_generate"]

class JobStatus:
    RUNNING: Final[str] = "running"
    SUCCEEDED: Final[str] = "succeeded"
    FAILED: Final[str] = "failed"
    EXPIRED: Final[str] = "expired"

JobStatusLiteral = Literal["running", "succeeded", "failed", "expired"]

class FluxModel:
    KLEIN_4B: Final[str] = "klein-4b"
    KLEIN_9B: Final[str] = "klein-9b"
    DEV: Final[str] = "dev"

FluxModelLiteral = Literal["klein-4b", "klein-9b", "dev"]

class AspectRatio:
    R_1_1: Final[str] = "1:1"
    R_16_9: Final[str] = "16:9"
    R_9_16: Final[str] = "9:16"
    R_4_3: Final[str] = "4:3"
    R_3_4: Final[str] = "3:4"
    R_3_2: Final[str] = "3:2"
    R_2_3: Final[str] = "2:3"
    R_4_5: Final[str] = "4:5"
    R_5_4: Final[str] = "5:4"
    R_21_9: Final[str] = "21:9"

AspectRatioLiteral = Literal["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "4:5", "5:4", "21:9"]

class ImageResolution:
    STANDARD: Final[str] = "standard"
    HD: Final[str] = "hd"

ImageResolutionLiteral = Literal["standard", "hd"]

class ViewportPreset:
    DESKTOP: Final[str] = "desktop"
    TABLET: Final[str] = "tablet"
    MOBILE: Final[str] = "mobile"

ViewportPresetLiteral = Literal["desktop", "tablet", "mobile"]

class ImageFormat:
    PNG: Final[str] = "png"
    JPEG: Final[str] = "jpeg"
    WEBP: Final[str] = "webp"
    AVIF: Final[str] = "avif"

ImageFormatLiteral = Literal["png", "jpeg", "webp", "avif"]

class ScreenshotType:
    PNG: Final[str] = "png"
    JPEG: Final[str] = "jpeg"
    WEBP: Final[str] = "webp"

ScreenshotTypeLiteral = Literal["png", "jpeg", "webp"]

class FitMode:
    SCALE_DOWN: Final[str] = "scale-down"
    CONTAIN: Final[str] = "contain"
    COVER: Final[str] = "cover"
    CROP: Final[str] = "crop"
    PAD: Final[str] = "pad"
    SCALE_UP: Final[str] = "scale-up"

FitModeLiteral = Literal["scale-down", "contain", "cover", "crop", "pad", "scale-up"]

class WatermarkPosition:
    TOP_LEFT: Final[str] = "top-left"
    TOP_RIGHT: Final[str] = "top-right"
    BOTTOM_LEFT: Final[str] = "bottom-left"
    BOTTOM_RIGHT: Final[str] = "bottom-right"
    CENTER: Final[str] = "center"
    TILE: Final[str] = "tile"

WatermarkPositionLiteral = Literal["top-left", "top-right", "bottom-left", "bottom-right", "center", "tile"]

class WaitUntil:
    LOAD: Final[str] = "load"
    DOMCONTENTLOADED: Final[str] = "domcontentloaded"
    NETWORKIDLE0: Final[str] = "networkidle0"
    NETWORKIDLE2: Final[str] = "networkidle2"

WaitUntilLiteral = Literal["load", "domcontentloaded", "networkidle0", "networkidle2"]

class MediaType:
    SCREEN: Final[str] = "screen"
    PRINT: Final[str] = "print"

MediaTypeLiteral = Literal["screen", "print"]

class MarkdownSource:
    AUTO: Final[str] = "auto"
    PAGE: Final[str] = "page"
    DOCUMENT: Final[str] = "document"

MarkdownSourceLiteral = Literal["auto", "page", "document"]

class TranscribeTask:
    TRANSCRIBE: Final[str] = "transcribe"
    TRANSLATE: Final[str] = "translate"

TranscribeTaskLiteral = Literal["transcribe", "translate"]

class TranscribeTimestamps:
    NONE: Final[str] = "none"
    SEGMENT: Final[str] = "segment"
    WORD: Final[str] = "word"

TranscribeTimestampsLiteral = Literal["none", "segment", "word"]

class TranscribeFormat:
    JSON: Final[str] = "json"
    TEXT: Final[str] = "text"
    SRT: Final[str] = "srt"
    VTT: Final[str] = "vtt"

TranscribeFormatLiteral = Literal["json", "text", "srt", "vtt"]
