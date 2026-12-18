# spork-run

Official zero-dependency Python SDK for [Spork API](https://spork.run) — 8 pay-as-you-go web, document, image, audio, and FLUX.2 generation tools on one prepaid credit balance.

- **Zero runtime dependencies** — Python 3.10+ stdlib only (`SporkClient` sync + `AsyncSporkClient` asyncio).
- **Drop-in HTTP transport** — plug in `httpx.AsyncClient`, custom proxies, or test stubs.
- **Safe retries** — retries `429` (respecting `Retry-After`) and `502`/`503` only on `GET` or requests carrying an `Idempotency-Key`.
- **Concurrency helper** — `spork.batch(items, fn, concurrency=8)` keeps bulk workloads aligned with Spork's concurrency tiers.
- **Zero-storage binary mode** — stream PNG, WebP, AVIF, and PDF bytes directly with `store=False`.

## Install

```bash
pip install spork-run
```

## Quickstart (Sync)

```python
import os
from spork_run import SporkClient

spork = SporkClient(auto_idempotency_key=True)  # reads SPORK_API_KEY from env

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

## Asyncio & Batching

```python
import asyncio, os
from spork_run import AsyncSporkClient

async def main():
    spork = AsyncSporkClient(api_key=os.environ["SPORK_API_KEY"], auto_idempotency_key=True)
    urls = ["https://example.com/a", "https://example.com/b", "https://example.com/c"]
    pages = await spork.batch(
        urls,
        lambda u: spork.url_to_markdown(u, only_main_content=True),
        concurrency=8,
    )
    print(len(pages))

asyncio.run(main())
```

## Local File Uploads, Raw Captions & Error Helpers

```python
from pathlib import Path
from spork_run import SporkApiError

# Multipart upload (bg-remove / image transform up to 20 MB, audio up to 12 MB)
cutout = spork.remove_background_file_binary(
    Path("product.jpg").read_bytes(), "product.jpg", content_type="image/jpeg", crop=True, store=False
)
srt = spork.transcribe_file_raw(
    Path("clip.mp3").read_bytes(), "clip.mp3", content_type="audio/mpeg", response_format="srt"
)
print(srt.text)

try:
    spork.screenshot(url="https://example.com")
except SporkApiError as err:
    if err.is_insufficient_credits:
        pass  # top up credits
    elif err.is_retryable:
        pass  # requeue after err.retry_after_seconds
```

## Verify Webhook Signatures

```python
from spork_run import verify_webhook_signature

ok = verify_webhook_signature(
    raw_body,
    request.headers.get("X-Spork-Signature"),
    os.environ["SPORK_WEBHOOK_SECRET"],
)
```

## Links

- Docs & API Reference: https://spork.run/docs/quickstart
- OpenAPI 3.1 Spec: https://api.spork.run/openapi.json
- MCP Server for AI Agents: https://spork.run/mcp
- License: MIT
