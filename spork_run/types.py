"""Generated from OpenAPI 0.8.0 (071b9ec9fb9e). Do not edit manually."""

from __future__ import annotations

from typing import Any, Literal, TypedDict

WebhookFormat = Literal["auto", "spork", "slack", "discord", "telegram", "teams", "google_chat", "mattermost", "ntfy"]

class _PageNotes(TypedDict, total=False):
    #: True when the page was still loading at the wait limit, so late content may be missing.
    partial_load: bool

class _PageTextNotes(_PageNotes, total=False):
    #: HTTP status the page answered with, when the browser reported one.
    http_status: int

class _ImageNotes(TypedDict, total=False):
    #: True when the image came back in a different format from the one requested; see the content type.
    format_fallback: bool

class RemoveBackgroundRequest(TypedDict, total=False):
    image_url: str
    format: Literal["image/png", "image/webp", "image/jpeg", "png", "webp", "jpeg", "jpg", "auto"]
    width: int
    height: int
    fit: Literal["scale-down", "contain", "cover"]
    quality: int
    bg_color: str
    bg_image_url: str
    crop: bool
    crop_margin: int | str
    size: Literal["preview", "small", "regular", "medium", "hd", "full", "4k", "50MP", "auto"]
    channels: Literal["rgba"]
    type: Literal["auto", "person", "product", "car", "animal", "graphic", "transportation"]
    type_level: Literal["1", "2", "none", "latest"]
    semitransparency: bool
    add_shadow: bool
    shadow_type: str
    shadow_opacity: float | str
    roi: str
    scale: str
    position: str
    image_file_b64: str
    store: bool
    webhook_url: str
    webhook_format: Literal["auto", "spork", "slack", "discord", "telegram", "teams", "google_chat", "mattermost", "ntfy"]

class RemoveBackgroundResponse(_ImageNotes):
    job_id: str
    status: Literal["succeeded"]
    idempotent_replay: bool
    url: str | None
    expires_at: str | None
    content_type: str
    output_bytes: int
    credits_used: int
    balance_remaining: int
    latency_ms: int

class TransformImageRequest(TypedDict, total=False):
    image_url: str
    width: int
    height: int
    fit: Literal["scale-down", "contain", "cover", "crop", "pad", "scale-up"]
    format: Literal["png", "jpeg", "webp", "avif"]
    quality: int
    background: str
    rotate: int
    blur: int
    sharpen: float
    upscale: bool
    watermark_url: str
    watermark_position: Literal["top-left", "top-right", "bottom-left", "bottom-right", "center", "tile"]
    watermark_opacity: float
    watermark_width: int
    watermark_padding: int
    image_file_b64: str
    store: bool
    webhook_url: str
    webhook_format: Literal["auto", "spork", "slack", "discord", "telegram", "teams", "google_chat", "mattermost", "ntfy"]

class TransformImageResponse(_ImageNotes):
    job_id: str
    status: Literal["succeeded"]
    idempotent_replay: bool
    url: str | None
    expires_at: str | None
    content_type: str
    output_bytes: int
    credits_used: int
    balance_remaining: int
    latency_ms: int

class HtmlToPdfRequest(TypedDict, total=False):
    url: str
    html: str
    format: str
    landscape: bool
    print_background: bool
    wait_until: Literal["load", "domcontentloaded", "networkidle0", "networkidle2"]
    block_banners: bool
    margin: dict[str, Any]
    scale: float
    page_ranges: str
    width: str
    height: str
    header_html: str
    footer_html: str
    prefer_css_page_size: bool
    media: Literal["screen", "print"]
    wait_for_selector: str
    delay_ms: int
    timeout_ms: int
    headers: dict[str, str]
    cookies: list[dict[str, Any]]
    basic_auth: dict[str, Any]
    user_agent: str
    hide_selectors: list[str]
    css: str
    block_ads: bool
    store: bool
    webhook_url: str
    webhook_format: Literal["auto", "spork", "slack", "discord", "telegram", "teams", "google_chat", "mattermost", "ntfy"]

class HtmlToPdfResponse(_PageNotes):
    job_id: str
    status: Literal["succeeded"]
    idempotent_replay: bool
    url: str | None
    expires_at: str | None
    content_type: str
    output_bytes: int
    credits_used: int
    balance_remaining: int
    latency_ms: int

class ScreenshotWebsiteRequest(TypedDict, total=False):
    url: str
    html: str
    full_page: bool
    viewport_preset: Literal["desktop", "tablet", "mobile"]
    width: int
    height: int
    device_scale_factor: int
    omit_background: bool
    block_banners: bool
    wait_until: Literal["load", "domcontentloaded", "networkidle0", "networkidle2"]
    quality: int
    type: Literal["png", "jpeg", "webp"]
    selector: str
    clip: dict[str, Any]
    scroll_page: bool
    media: Literal["screen", "print"]
    wait_for_selector: str
    delay_ms: int
    timeout_ms: int
    headers: dict[str, str]
    cookies: list[dict[str, Any]]
    basic_auth: dict[str, Any]
    user_agent: str
    hide_selectors: list[str]
    css: str
    block_ads: bool
    store: bool
    webhook_url: str
    webhook_format: Literal["auto", "spork", "slack", "discord", "telegram", "teams", "google_chat", "mattermost", "ntfy"]

class ScreenshotWebsiteResponse(_PageNotes):
    job_id: str
    status: Literal["succeeded"]
    idempotent_replay: bool
    url: str | None
    expires_at: str | None
    content_type: str
    output_bytes: int
    credits_used: int
    balance_remaining: int
    latency_ms: int

class UrlToMarkdownRequest(TypedDict, total=False):
    url: str
    source: Literal["auto", "page", "document"]
    only_main_content: bool
    wait_for_selector: str
    delay_ms: int
    timeout_ms: int
    headers: dict[str, str]
    cookies: list[dict[str, Any]]
    basic_auth: dict[str, Any]
    user_agent: str
    hide_selectors: list[str]
    css: str
    block_ads: bool
    store: bool
    webhook_url: str
    webhook_format: Literal["auto", "spork", "slack", "discord", "telegram", "teams", "google_chat", "mattermost", "ntfy"]

class UrlToMarkdownResponse(_PageTextNotes):
    job_id: str
    status: Literal["succeeded"]
    idempotent_replay: bool
    markdown: str
    url: str | None
    expires_at: str | None
    credits_used: int
    balance_remaining: int
    latency_ms: int

class UrlToJsonRequest(TypedDict, total=False):
    url: str
    schema: dict[str, Any]
    instructions: str
    wait_for_selector: str
    delay_ms: int
    timeout_ms: int
    headers: dict[str, str]
    cookies: list[dict[str, Any]]
    basic_auth: dict[str, Any]
    user_agent: str
    hide_selectors: list[str]
    css: str
    block_ads: bool
    store: bool
    webhook_url: str
    webhook_format: Literal["auto", "spork", "slack", "discord", "telegram", "teams", "google_chat", "mattermost", "ntfy"]

class UrlToJsonResponse(_PageTextNotes):
    job_id: str
    status: Literal["succeeded"]
    idempotent_replay: bool
    data: dict[str, Any]
    url: str | None
    expires_at: str | None
    credits_used: int
    balance_remaining: int
    latency_ms: int

class TranscribeAudioRequest(TypedDict, total=False):
    audio_url: str
    language: str
    task: Literal["transcribe", "translate"]
    vad_filter: bool
    timestamps: Literal["none", "segment", "word"]
    response_format: Literal["json", "text", "srt", "vtt"]
    prompt: str
    prefix: str
    timestamp_offset_seconds: float
    audio_b64: str
    response: Literal["json", "binary", "raw"]
    store: bool
    webhook_url: str
    webhook_format: Literal["auto", "spork", "slack", "discord", "telegram", "teams", "google_chat", "mattermost", "ntfy"]

class TranscribeAudioResponse(TypedDict, total=False):
    job_id: str
    status: Literal["succeeded"]
    idempotent_replay: bool
    text: str
    format: Literal["json", "text", "srt", "vtt"]
    srt: str
    vtt: str
    segments: list[dict[str, Any]]
    words: list[dict[str, Any]]
    duration_seconds: float
    language: str | None
    url: str | None
    expires_at: str | None
    credits_used: int
    balance_remaining: int
    latency_ms: int

class GenerateImageRequest(TypedDict, total=False):
    prompt: str
    model: Literal["klein-4b", "klein-9b", "dev"]
    aspect_ratio: Literal["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "4:5", "5:4", "21:9"]
    resolution: Literal["standard", "hd"]
    width: int
    height: int
    transparent_background: bool
    steps: int
    seed: int
    reference_image_urls: list[str]
    store: bool
    webhook_url: str
    webhook_format: Literal["auto", "spork", "slack", "discord", "telegram", "teams", "google_chat", "mattermost", "ntfy"]

class GenerateImageResponse(TypedDict, total=False):
    job_id: str
    status: Literal["succeeded"]
    idempotent_replay: bool
    url: str | None
    expires_at: str | None
    content_type: str
    output_bytes: int
    credits_used: int
    balance_remaining: int
    latency_ms: int
    model: Literal["klein-4b", "klein-9b", "dev"]
    width: int
    height: int
    aspect_ratio: Literal["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "4:5", "5:4", "21:9"]
    seed: int
    transparent_background: bool

class EstimateCostRequest(TypedDict, total=False):
    tool: Literal["bg_remove", "image_transform", "html_to_pdf", "screenshot", "url_to_markdown", "url_to_json", "transcribe", "image_generate"]
    quantity: int
    items: list[dict[str, Any]]
    model: Literal["klein-4b", "klein-9b", "dev"]
    full_page: bool
    duration_seconds: float
    width: int
    height: int
    aspect_ratio: Literal["1:1", "16:9", "9:16", "4:3", "3:4", "3:2", "2:3", "4:5", "5:4", "21:9"]
    resolution: Literal["standard", "hd"]
    transparent_background: bool
    steps: int
    reference_images: int

class EstimateCostResponse(TypedDict, total=False):
    tool: Literal["bg_remove", "image_transform", "html_to_pdf", "screenshot", "url_to_markdown", "url_to_json", "transcribe", "image_generate"]
    variant: str
    quantity: int
    unit_credits: int
    credits: int
    usd: float
    items: list[dict[str, Any]]
    recommended_pack: dict[str, Any]
    covered_by_current_balance: bool
    balance_credits: int

class GetBalanceResponse(TypedDict, total=False):
    account_id: str
    tier: Literal["free", "paid"]
    balance_credits: int
    monthly_credits: int
    total_available_credits: int
    reserved_credits: int
    credits_expires_at: str | None
    usd_value: float
    max_credits_per_call: int | None
    daily_credit_limit: int | None
    allowed_tools: list[Literal["bg_remove", "image_transform", "html_to_pdf", "screenshot", "url_to_markdown", "url_to_json", "transcribe", "image_generate"]] | None
    scopes: list[str]
    limits: dict[str, Any]

class ListJobsResponse(TypedDict, total=False):
    jobs: list[dict[str, Any]]
    next_cursor: str | None

class GetJobResponse(TypedDict, total=False):
    job_id: str
    tool: Literal["bg_remove", "image_transform", "html_to_pdf", "screenshot", "url_to_markdown", "url_to_json", "transcribe", "image_generate"]
    variant: str | None
    status: Literal["running", "succeeded", "failed", "expired"]
    idempotent_replay: bool
    url: str | None
    expires_at: str | None
    content_type: str | None
    output_bytes: int | None
    credits_used: int
    balance_remaining: int
    latency_ms: int | None
    error_code: str | None
    error_message: str | None
    metadata: dict[str, Any]
    created_at: str
    completed_at: str | None

class PurgeJobResponse(TypedDict):
    purged: Literal[True]
    job_id: str
    r2_deleted: bool

class UsageResponse(TypedDict, total=False):
    window_days: int
    total_jobs: int
    succeeded_jobs: int
    failed_jobs: int
    total_credits_spent: int
    by_tool: list[dict[str, Any]]
    by_day: list[dict[str, Any]]
    recent_ledger: list[dict[str, Any]]

class BillingPacksResponse(TypedDict):
    credit_usd_value: float
    sandbox_free_credits: int
    free_trial_credits: int
    credit_expiry_days: int
    free_trial_expiry_days: int
    tool_prices: dict[str, Any]
    packs: list[dict[str, Any]]
    subscriptions: list[dict[str, Any]]

class WebhookSecretResponse(TypedDict):
    webhook_signing_secret: str

class RotateWebhookSecretResponse(TypedDict):
    webhook_signing_secret: str
    rotated: Literal[True]

class TestWebhookResponse(TypedDict, total=False):
    delivery_id: str
    delivered: bool
    format: WebhookFormat
    attempts: int
    http_status: int | None
    latency_ms: int
    error_message: str | None

class ListWebhookDeliveriesResponse(TypedDict):
    deliveries: list[dict[str, Any]]

class AccountSubscription(TypedDict):
    plan_id: Literal["starter", "builder", "growth", "scale"]
    plan_name: str
    credits: int
    monthly_price_cents: int
    status: str
    cancel_at_period_end: bool
    current_period_end: str | None

class ListSubscriptionsResponse(TypedDict):
    subscriptions: list[AccountSubscription]

class CreateCheckoutRequest(TypedDict, total=False):
    pack_id: Literal["2k", "11k", "25k", "150k"]
    plan_id: Literal["starter", "builder", "growth", "scale"]
    success_url: str
    cancel_url: str

class CreateCheckoutResponse(TypedDict, total=False):
    checkout_url: str
    session_id: str
    pack_id: Literal["2k", "11k", "25k", "150k"]
    plan_id: Literal["starter", "builder", "growth", "scale"]
    credits: int
    price_usd: float

class CreateBillingPortalResponse(TypedDict):
    portal_url: str

class WebhookEvent(TypedDict):
    """Body of a signed webhook in the default ``spork`` format (returned by ``construct_webhook_event``)."""

    id: str
    event: Literal["job.succeeded", "webhook.test"]
    timestamp: str
    data: dict[str, Any]
