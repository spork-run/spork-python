import base64
import http.server
import json
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request

from spork_run import (
    AspectRatio,
    FluxModel,
    SporkApiError,
    SporkClient,
    Tool,
    ViewportPreset,
    construct_webhook_event,
)

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAIAAABLbSncAAAAEUlEQVR4nGP4/8gLK2IYWhIAZDKKwbLgKiQAAAAASUVORK5CYII="
)


def main() -> None:
    api_key = os.environ.get("SPORK_API_KEY")
    if not api_key:
        print("Set SPORK_API_KEY to run the live smoke test.", file=sys.stderr)
        sys.exit(1)

    with SporkClient(api_key=api_key, auto_idempotency_key=True) as spork:
        balance = spork.get_balance()
        assert balance["account_id"]
        print("1. get_balance:", balance["tier"], balance["total_available_credits"])

        quote = spork.estimate_cost(
            tool=Tool.IMAGE_GENERATE,
            model=FluxModel.KLEIN_4B,
            aspect_ratio=AspectRatio.R_16_9,
            transparent_background=True,
        )
        assert quote["credits"] == 3
        print("2. estimate_cost:", quote["credits"], quote["usd"])

        batch_tools = [Tool.SCREENSHOT, Tool.HTML_TO_PDF, Tool.URL_TO_MARKDOWN]
        quotes = spork.batch(batch_tools, lambda t: spork.estimate_cost(tool=t), concurrency=3)
        assert len(quotes) == 3 and all(q["credits"] == 1 for q in quotes)
        print("3. batch (3 concurrent estimates): ok")

        saw_404 = False
        try:
            spork.get_job("job_ci_nonexistent_000")
        except SporkApiError as err:
            assert err.status == 404
            assert err.is_retryable is False
            saw_404 = True
        assert saw_404
        print("4. get_job 404 error decoding: ok")

        idem_key = SporkClient.new_idempotency_key()
        md1 = spork.url_to_markdown("https://example.com", only_main_content=True, idempotency_key=idem_key)
        assert "example domain" in md1["markdown"].lower()
        md2 = spork.url_to_markdown("https://example.com", only_main_content=True, idempotency_key=idem_key)
        assert md2["job_id"] == md1["job_id"]
        print("5. url_to_markdown + live Idempotency-Key replay:", md1["job_id"], len(md1["markdown"]))

        pdf = spork.html_to_pdf_binary(
            html="<h1>Spork Smoke Test</h1><p>Zero-storage PDF check.</p>",
            format="A4",
            store=False,
        )
        assert pdf.data.startswith(b"%PDF-")
        print("6. html_to_pdf_binary:", len(pdf.data), pdf.job_id)

        webp = spork.image_transform_file_binary(
            TINY_PNG,
            "tiny.png",
            content_type="image/png",
            width=16,
            height=16,
            format="webp",
            store=False,
        )
        assert webp.data[:4] == b"RIFF" and webp.data[8:12] == b"WEBP"
        print("7. image_transform_file_binary (live multipart -> WebP):", len(webp.data), webp.job_id)

        webhook_public_url = os.environ.get("SPORK_WEBHOOK_PUBLIC_URL", "").strip()
        webhook_listen_port = int(os.environ.get("SPORK_WEBHOOK_LISTEN_PORT", "0") or "0")
        webhook_secret = os.environ.get("SPORK_WEBHOOK_SECRET", "").strip()

        captured: dict[str, object] = {}
        received_evt = threading.Event()
        httpd: http.server.HTTPServer | None = None

        if webhook_public_url and webhook_listen_port > 0:
            class Handler(http.server.BaseHTTPRequestHandler):
                def do_GET(self) -> None:  # noqa: N802
                    if self.path == "/health":
                        self.send_response(200)
                        self.send_header("Content-Type", "text/plain")
                        self.end_headers()
                        self.wfile.write(b"ok")
                        return
                    self.send_response(404)
                    self.end_headers()

                def do_POST(self) -> None:  # noqa: N802
                    if self.path == "/webhook":
                        length = int(self.headers.get("Content-Length", "0"))
                        raw = self.rfile.read(length)
                        captured["raw_body"] = raw
                        captured["headers"] = {k.lower(): v for k, v in self.headers.items()}
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.end_headers()
                        self.wfile.write(b'{"ok":true}')
                        received_evt.set()
                        return
                    self.send_response(404)
                    self.end_headers()

                def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                    return

            httpd = http.server.HTTPServer(("127.0.0.1", webhook_listen_port), Handler)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()

            health_url = urllib.parse.urljoin(webhook_public_url, "/health")
            tunnel_ready = False
            for _ in range(25):
                try:
                    with urllib.request.urlopen(health_url, timeout=3) as resp:
                        if resp.status == 200 and resp.read() == b"ok":
                            tunnel_ready = True
                            break
                except Exception:
                    pass
                time.sleep(1)
            assert tunnel_ready, f"Quick Tunnel did not become reachable at {health_url}"

        try:
            shot_kwargs: dict[str, object] = {
                "url": "https://example.com",
                "viewport_preset": ViewportPreset.DESKTOP,
            }
            if webhook_public_url and httpd is not None:
                shot_kwargs["webhook_url"] = webhook_public_url
            shot = spork.screenshot(**shot_kwargs)
            assert shot["url"]
            print("8. screenshot:", shot["job_id"], shot["output_bytes"])

            if httpd is not None:
                assert received_evt.wait(timeout=15), "timed out waiting for live webhook POST"
                raw_body = captured["raw_body"]
                headers = captured["headers"]
                assert isinstance(raw_body, bytes) and isinstance(headers, dict)
                assert "x-spork-signature" not in headers, "legacy X-Spork-Signature must not be sent"
                assert headers.get("webhook-id")
                assert re.fullmatch(r"\d+", headers.get("webhook-timestamp", ""))
                assert re.fullmatch(r"v1,[A-Za-z0-9+/]{43}=", headers.get("webhook-signature", ""))
                if webhook_secret:
                    evt = construct_webhook_event(raw_body, headers, webhook_secret)
                    assert evt["event"] == "job.succeeded"
                    assert evt["id"] == headers["webhook-id"]
                    assert evt["data"]["job_id"] == shot["job_id"]
                    print("8b. live Standard Webhooks delivery + HMAC signature verified:", headers["webhook-id"])
                else:
                    parsed = json.loads(raw_body.decode("utf-8"))
                    assert parsed["event"] == "job.succeeded"
                    assert parsed["id"] == headers["webhook-id"]
                    assert parsed["data"]["job_id"] == shot["job_id"]
                    print("8b. live Standard Webhooks delivery verified:", headers["webhook-id"])

            purged = spork.delete_job(shot["job_id"])
            assert purged["purged"] is True
            print("9. delete_job:", purged)
        finally:
            if httpd is not None:
                httpd.shutdown()
                httpd.server_close()

        cutout = spork.remove_background_binary(
            image_url="https://spork.run/samples/lamp.jpg",
            store=False,
        )
        assert cutout.data[:4] == b"\x89PNG"
        print("10. remove_background_binary:", len(cutout.data), cutout.job_id)

        srt = spork.transcribe_raw(
            audio_url="https://spork.run/samples/jfk-moon.mp3",
            response_format="srt",
        )
        assert "-->" in srt.text
        print("11. transcribe_raw (SRT):", len(srt.text), srt.job_id)

        extracted = spork.url_to_json(
            url="https://example.com",
            schema={"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"]},
        )
        assert isinstance(extracted["data"], dict)
        print("12. url_to_json:", extracted["job_id"], extracted["data"])

        if balance["tier"] != "free":
            gen = spork.generate_image_binary(
                prompt="minimalist yellow spork icon on white background",
                model=FluxModel.KLEIN_4B,
                aspect_ratio=AspectRatio.R_1_1,
                store=False,
            )
            assert len(gen.data) > 500
            print("13. generate_image_binary (FLUX.2):", len(gen.data), gen.job_id)
        else:
            print("13. generate_image_binary (FLUX.2): skipped on tier=free")

    print("ALL LIVE SMOKE CHECKS PASSED")


if __name__ == "__main__":
    main()
