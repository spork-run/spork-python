# spork-run

Official zero-dependency Python SDK for the [Spork API](https://spork.run): 8 pay-as-you-go web, document, image, audio, and FLUX.2 generation tools on one prepaid credit balance.

- **Zero runtime dependencies**: Python 3.10+ stdlib only (`SporkClient` sync + `AsyncSporkClient` asyncio), typed with `py.typed`.
- **Drop-in HTTP transport**: Plug in `AsyncSporkClient.from_httpx(client)`, custom openers, proxies, or test stubs.
- **Safe retries**: Retries `429` (honoring numeric and HTTP-date `Retry-After` up to 30s), `502`/`503`/`504`, and transport errors with jitter, only on `GET` or requests carrying an `Idempotency-Key`.
- **Bounded concurrency**: `spork.batch(items, fn, concurrency=8, return_exceptions=False)` preserves order and cancels sibling tasks on fail-fast.
- **Zero-storage binary mode**: Stream PNG, WebP, AVIF, and PDF bytes directly with `store=False`.

## Install

```bash
pip install spork-run
```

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

`*_file` methods accept `Path`, raw `bytes`, or binary file objects (`BinaryIO`) with automatic filename and MIME detection:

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
from spork_run import WEBHOOK_SIGNATURE_HEADER, construct_webhook_event

event = construct_webhook_event(
    raw_body,
    request.headers.get(WEBHOOK_SIGNATURE_HEADER),
    os.environ["SPORK_WEBHOOK_SECRET"],
)
```

## Security & Supply Chain

- **Zero dependencies & plain source**: Pure readable Python modules shipped directly. No compiled extensions, no install-time scripts, and no telemetry.
- **Safe defaults**: Refuses automatic `3xx` redirects so `Authorization` headers never leak cross-origin; `__repr__` redacts API keys from logs and tracebacks.
- **Verified releases**: Published from public GitHub Actions via PyPI OIDC Trusted Publishing. See [SECURITY.md](https://github.com/spork-run/.github/blob/main/SECURITY.md).

## Links

- Docs & Quickstart: https://spork.run/docs/quickstart
- Pricing: https://spork.run/pricing
- OpenAPI 3.1 Spec: https://api.spork.run/openapi.json
- MCP Server for AI Agents: https://spork.run/mcp
- License: MIT
