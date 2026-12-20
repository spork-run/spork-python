# spork-run

[![CI](https://github.com/spork-run/spork-python/actions/workflows/ci.yml/badge.svg)](https://github.com/spork-run/spork-python/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/spork-run?color=2557d6)](https://pypi.org/project/spork-run/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0-2557d6.svg)](https://spork.run/sdk/python)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B%20%C2%B7%20py.typed-141413.svg)](https://spork.run/sdk/python)
[![License: MIT](https://img.shields.io/badge/license-MIT-16a34a.svg)](./LICENSE)

<p>
  <a href="https://spork.run/sdk/python">
    <img src="https://spork.run/og/sdk-python.png" alt="Spork Python SDK (spork-run)" width="720" />
  </a>
</p>

Zero-dependency Python SDK (sync and `asyncio`) for the [Spork API](https://spork.run): **background removal**, **WebP/AVIF image resizing and upscaling**, **Whisper audio transcription (SRT/VTT)**, **HTML to PDF**, **website screenshots**, **URL to Markdown and JSON extraction**, and **FLUX.2 image generation** on one prepaid credit balance.

No PyTorch, CUDA, ONNX, Playwright, ImageMagick, or FFmpeg required. Installs cleanly in `python:3.12-slim` containers for FastAPI, LangGraph, Django, and Celery workers.

- **Zero runtime dependencies**: Python 3.10+ stdlib only (`SporkClient` sync + `AsyncSporkClient` asyncio), typed with PEP 561 `py.typed` and `TypedDict` schemas.
- **Drop-in HTTP transport**: Plug in `AsyncSporkClient.from_httpx(client)`, custom openers, proxies, or test stubs.
- **Safe retries**: Retries `429` (honoring numeric and HTTP-date `Retry-After` up to 30s), `502`/`503`/`504`, and transport errors with jitter, only on `GET` or requests carrying an `Idempotency-Key`.
- **Bounded concurrency**: `spork.batch(items, fn, concurrency=8, return_exceptions=False)` preserves order and cancels sibling tasks on fail-fast.
- **Zero-storage binary mode**: Stream PNG, WebP, AVIF, and PDF bytes directly with `store=False`.

## Install

```bash
pip install spork-run
# or with uv:
uv add spork-run
```

Published on [PyPI](https://pypi.org/project/spork-run/) · Full docs at [spork.run/sdk/python](https://spork.run/sdk/python)

## Quickstart (Sync)

```python
from spork_run import SporkClient

# Reads SPORK_API_KEY from env automatically when api_key is omitted
with SporkClient(auto_idempotency_key=True) as spork:
    # Website screenshot (1 credit = $0.005)
    shot = spork.screenshot(url="https://stripe.com", viewport_preset="desktop", block_banners=True)
    print(shot["url"], shot["credits_used"])

    # FLUX.2 image with transparent background in one call
    img = spork.generate_image(
        prompt="Minimalist ceramic pour-over coffee dripper, studio lighting",
        aspect_ratio="4:5",
        transparent_background=True,
    )
    print(img["url"], img["seed"])

    # Zero-storage PDF bytes
    pdf = spork.html_to_pdf_binary(
        html="<h1>Invoice #1042</h1><p>Total: $240.00</p>",
        format="A4",
        print_background=True,
        store=False,
    )
    with open("invoice.pdf", "wb") as f:
        f.write(pdf.data)
```

## Asyncio, `httpx`, & Batching

```python
import asyncio
from spork_run import AsyncSporkClient

async def main() -> None:
    async with AsyncSporkClient(auto_idempotency_key=True) as spork:
        urls = ["https://example.com/a", "https://example.com/b", "https://example.com/c"]
        pages = await spork.batch(
            urls,
            lambda u: spork.url_to_markdown(u, only_main_content=True),
            concurrency=8,
        )
        print(len(pages))

asyncio.run(main())
```

To reuse a shared `httpx.AsyncClient` connection pool:

```python
import httpx
from spork_run import AsyncSporkClient

async with httpx.AsyncClient(follow_redirects=False) as http:
    spork = AsyncSporkClient.from_httpx(http, auto_idempotency_key=True)
    bal = await spork.get_balance()
```

## Local File Uploads, Raw Captions & Error Helpers

`*_file` methods accept a path (`str` or `Path`), raw `bytes`, or binary file objects (`BinaryIO`) with automatic filename and MIME detection. `remove_background_file*` also takes `bg_image_file=` and `image_transform_file*` takes `watermark_file=` for a second upload. `BinaryResult` / `RawTextResult` carry `job_id`, `credits_charged`, `credits_remaining`, `result_url` and `idempotent_replay` from the response headers:

```python
from pathlib import Path
from spork_run import SporkApiError, SporkClient, SporkError, SporkTimeoutError

spork = SporkClient(auto_idempotency_key=True)

# Multipart upload (bg-remove / image transform up to 20 MB, audio up to 12 MB)
cutout = spork.remove_background_file_binary(Path("product.jpg"), crop=True, store=False)
srt = spork.transcribe_file_raw(Path("clip.mp3"), response_format="srt")
print(srt.text)

try:
    spork.screenshot(url="https://example.com")
except SporkApiError as err:
    if err.is_insufficient_credits:
        pass  # top up credits
    elif err.is_retryable:
        pass  # requeue after err.retry_after_seconds
except SporkTimeoutError:
    pass
except SporkError:
    pass
```

## Verify Webhook Signatures

```python
import os
from spork_run import construct_webhook_event

# Verifies Standard Webhooks headers (webhook-id, webhook-timestamp, webhook-signature)
event = construct_webhook_event(
    raw_body,
    request.headers,
    os.environ["SPORK_WEBHOOK_SECRET"],
)
# event == {"id": "...", "event": "job.succeeded", "timestamp": "...", "data": {...}}  (typed as WebhookEvent)
```

`request.headers` can be a dict, Starlette/FastAPI, Django (`request.headers` or `request.META`), aiohttp, or Flask/Werkzeug headers.

## All 8 Tools & Helpers

| Capability | Methods | Endpoint | Cost |
| :--- | :--- | :--- | :--- |
| Website screenshots | `screenshot`, `screenshot_binary` | `POST /v1/screenshot` | 1 credit ($0.005) |
| URL & document to Markdown (RAG) | `url_to_markdown` | `POST /v1/markdown` | 1 credit ($0.005) |
| Structured JSON extraction | `url_to_json` | `POST /v1/extract` | 5 credits ($0.025) |
| HTML / URL to PDF invoices | `html_to_pdf`, `html_to_pdf_binary` | `POST /v1/pdf` | 1 credit ($0.005) |
| Background removal (BiRefNet) | `remove_background`, `remove_background_binary`, `remove_background_file`, `remove_background_file_binary` | `POST /v1/bg-remove` | 1 credit ($0.005) |
| Image transform, WebP/AVIF & 2x upscale | `image_transform`, `image_transform_binary`, `image_transform_file`, `image_transform_file_binary` | `POST /v1/image` | 1 credit ($0.005) |
| Audio transcription (Whisper, SRT/VTT) | `transcribe`, `transcribe_raw`, `transcribe_file`, `transcribe_file_raw` | `POST /v1/transcribe` | 1 credit/min ($0.30/hr) |
| FLUX.2 image generation & editing | `generate_image`, `generate_image_binary` | `POST /v1/image-generate` | from 2 credits ($0.01) |

Account, jobs & webhooks (0 credits): `get_balance`, `estimate_cost`, `list_jobs`, `get_job`, `delete_job`, `download_job`, `get_usage`, `get_billing_packs`, `list_billing_subscriptions`, `create_billing_checkout`, `create_billing_portal`, `get_webhook_secret`, `rotate_webhook_secret`, `test_webhook`, `list_webhook_deliveries`.

## Security & Supply Chain

- **Zero dependencies & plain source**: Pure readable Python modules shipped directly. No compiled extensions, no install-time scripts, and no telemetry.
- **Safe defaults**: Refuses automatic `3xx` redirects so `Authorization` headers never leak cross-origin; `__repr__` redacts API keys from logs and tracebacks.
- **Verified releases**: Published from public GitHub Actions via PyPI OIDC Trusted Publishing. See [SECURITY.md](https://github.com/spork-run/.github/blob/main/SECURITY.md).

## Links

- Python SDK Guide: https://spork.run/sdk/python
- Docs & Quickstart: https://spork.run/docs/quickstart
- Pricing: https://spork.run/pricing
- OpenAPI 3.1 Spec: https://api.spork.run/openapi.json
- MCP Server for AI Agents: https://spork.run/mcp
- License: MIT
