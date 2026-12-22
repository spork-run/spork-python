import asyncio
import hashlib
import hmac
import http.client
import http.server
import io
import json
import os
import pathlib
import secrets
import tempfile
import threading
import time
import unittest

from spork_run import (
    AsyncSporkClient,
    BinaryResult,
    SporkTransportError,
    RawTextResult,
    SporkApiError,
    SporkClient,
    SporkError,
    construct_webhook_event,
    verify_webhook_signature,
)


class TestSporkClient(unittest.TestCase):
    def test_01_auth_headers_and_idempotency_key(self) -> None:
        captured: dict = {}

        def fake_open(req, timeout):
            captured["url"] = req.full_url
            captured["headers"] = {k.lower(): v for k, v in req.header_items()}
            captured["body"] = json.loads(req.data.decode("utf-8"))
            return 200, {"content-type": "application/json", "x-request-id": "req_1"}, json.dumps(
                {"job_id": "job_1", "url": "https://cdn.spork.run/1.png", "credits_used": 1}
            ).encode("utf-8")

        client = SporkClient("spork_live_123", opener=fake_open)
        job = client.screenshot(url="https://example.com", viewport_preset="desktop", idempotency_key="idem-1")
        self.assertEqual(job["job_id"], "job_1")
        self.assertEqual(captured["headers"]["authorization"], "Bearer spork_live_123")
        self.assertEqual(captured["headers"]["idempotency-key"], "idem-1")
        self.assertTrue(captured["headers"]["x-spork-sdk"].startswith("spork-python/"))

    def test_02_env_api_key_fallback(self) -> None:
        prev = os.environ.get("SPORK_API_KEY")
        os.environ["SPORK_API_KEY"] = "spork_live_env_key"
        try:
            got_auth = None

            def fake_open(req, timeout):
                nonlocal got_auth
                got_auth = req.get_header("Authorization")
                return 200, {}, json.dumps({"account_id": "acct_1", "tier": "paid"}).encode()

            client = SporkClient(opener=fake_open)
            client.get_balance()
            self.assertEqual(got_auth, "Bearer spork_live_env_key")
        finally:
            if prev is None:
                os.environ.pop("SPORK_API_KEY", None)
            else:
                os.environ["SPORK_API_KEY"] = prev

    def test_03_retries_429_with_identical_idempotency_key(self) -> None:
        keys: list[str | None] = []

        def fake_open(req, timeout):
            keys.append(req.get_header("Idempotency-key"))
            if len(keys) == 1:
                return 429, {"retry-after": "0"}, json.dumps({"error": "concurrency_limit_exceeded", "message": "Busy"}).encode()
            return 200, {}, json.dumps({"job_id": "job_2", "markdown": "# OK", "credits_used": 1}).encode()

        client = SporkClient("spork_live_123", auto_idempotency_key=True, max_retries=2, opener=fake_open)
        out = client.url_to_markdown("https://example.com")
        self.assertEqual(len(keys), 2)
        self.assertTrue(keys[0] and keys[0] == keys[1])
        self.assertEqual(out["markdown"], "# OK")

    def test_04_bails_out_when_retry_after_exceeds_30s(self) -> None:
        calls = 0

        def fake_open(req, timeout):
            nonlocal calls
            calls += 1
            return 429, {"retry-after": "60"}, json.dumps({"error": "rate_limit_exceeded", "message": "Slow"}).encode()

        client = SporkClient("spork_live_123", auto_idempotency_key=True, max_retries=3, opener=fake_open)
        with self.assertRaises(SporkApiError) as ctx:
            client.url_to_markdown("https://example.com")
        self.assertEqual(calls, 1)
        self.assertTrue(ctx.exception.is_rate_limited)
        self.assertTrue(ctx.exception.is_retryable)
        self.assertEqual(ctx.exception.retry_after_seconds, 60.0)

    def test_05_no_retry_without_idempotency_key_and_error_helpers(self) -> None:
        calls = 0

        def fake_open(req, timeout):
            nonlocal calls
            calls += 1
            if calls == 1:
                return 503, {}, json.dumps({"error": "service_unavailable", "message": "Busy"}).encode()
            return 402, {}, json.dumps({"error": "insufficient_credits", "message": "Top up"}).encode()

        client = SporkClient("spork_live_123", max_retries=2, opener=fake_open)
        with self.assertRaises(SporkApiError) as ctx503:
            client.html_to_pdf(html="<h1>Hi</h1>")
        self.assertEqual(calls, 1)
        self.assertEqual(ctx503.exception.status, 503)
        self.assertTrue(ctx503.exception.is_retryable)
        self.assertFalse(ctx503.exception.is_insufficient_credits)

        with self.assertRaises(SporkApiError) as ctx402:
            client.html_to_pdf(html="<h1>Hi</h1>")
        self.assertEqual(calls, 2)
        self.assertTrue(ctx402.exception.is_insufficient_credits)
        self.assertFalse(ctx402.exception.is_retryable)

    def test_06_handles_html_502_and_non_json_200(self) -> None:
        client = SporkClient("spork_live_123", max_retries=0, opener=lambda req, t: (502, {"content-type": "text/html"}, b"<html>502</html>"))
        with self.assertRaises(SporkApiError) as ctx:
            client.get_balance()
        self.assertEqual(ctx.exception.status, 502)
        self.assertEqual(ctx.exception.code, "http_502")
        self.assertTrue(ctx.exception.is_retryable)

        client200 = SporkClient("spork_live_123", max_retries=0, opener=lambda req, t: (200, {"content-type": "text/html"}, b"<html>not json</html>"))
        with self.assertRaises(SporkApiError) as ctx2:
            client200.get_balance()
        self.assertEqual(ctx2.exception.status, 200)
        self.assertEqual(ctx2.exception.code, "invalid_response")

    def test_07_multipart_file_uploads(self) -> None:
        seen: list[tuple[str, str, bytes]] = []

        def fake_open(req, timeout):
            seen.append((req.full_url, req.get_header("Content-type") or "", req.data or b""))
            return 200, {}, json.dumps({"job_id": "job_up", "text": "ok", "credits_used": 1}).encode()

        client = SporkClient("spork_live_123", opener=fake_open)
        client.remove_background_file(b"\x89PNG", "shoe.png", content_type="image/png", crop=True)
        client.image_transform_file(b"\x89PNG", "shoe.png", format="webp", width=800)
        client.transcribe_file(b"\x00\x01", "clip.mp3", content_type="audio/mpeg", response_format="srt")

        self.assertIn('name="image_file"; filename="shoe.png"', seen[0][2].decode("latin1"))
        self.assertTrue(seen[0][1].startswith("multipart/form-data; boundary="))
        self.assertIn('name="image_file"; filename="shoe.png"', seen[1][2].decode("latin1"))
        self.assertIn('name="file"; filename="clip.mp3"', seen[2][2].decode("latin1"))

    def test_08_transcribe_raw_and_file_raw(self) -> None:
        def fake_open(req, timeout):
            return 200, {"content-type": "application/x-subrip", "x-job-id": "job_srt", "x-credits-charged": "1"}, b"1\n00:00:00,000 --> 00:00:01,000\nHi\n"

        client = SporkClient("spork_live_123", opener=fake_open)
        res = client.transcribe_raw(audio_url="https://example.com/a.mp3", response_format="srt")
        self.assertIsInstance(res, RawTextResult)
        self.assertIn("Hi", res.text)
        self.assertEqual(res.job_id, "job_srt")
        self.assertEqual(res.credits_charged, 1)

        res2 = client.transcribe_file_raw(b"\x00\x01", "a.mp3", response_format="srt")
        self.assertIn("Hi", res2.text)

    def test_09_binary_and_delete_job(self) -> None:
        methods = []

        def fake_open(req, timeout):
            methods.append((req.get_method(), req.full_url))
            if req.get_method() == "DELETE":
                return 200, {}, json.dumps({"purged": True, "job_id": "job/9", "r2_deleted": True}).encode()
            return 200, {"content-type": "image/png", "x-job-id": "job_9", "x-credits-charged": "3"}, b"\x89PNG"

        client = SporkClient("spork_live_123", opener=fake_open)
        res = client.generate_image_binary(prompt="mug", aspect_ratio="16:9", transparent_background=True, store=False)
        self.assertEqual(res.data, b"\x89PNG")
        self.assertEqual(res.credits_charged, 3)

        purged = client.delete_job("job/9")
        self.assertTrue(purged["purged"])
        self.assertEqual(methods[1], ("DELETE", "https://api.spork.run/v1/jobs/job%2F9"))

    def test_10_async_client_and_batch(self) -> None:
        async def run() -> None:
            in_flight = 0
            max_seen = 0

            async def fake_transport(method, url, headers, data, timeout):
                nonlocal in_flight, max_seen
                in_flight += 1
                max_seen = max(max_seen, in_flight)
                await asyncio.sleep(0.01)
                in_flight -= 1
                payload = json.loads(data.decode()) if data else {}
                return 200, {}, json.dumps({"url": payload.get("url"), "markdown": "ok"}).encode()

            client = AsyncSporkClient("spork_live_123", transport=fake_transport)
            urls = [f"https://example.com/{i}" for i in range(6)]
            out = await client.batch(urls, lambda u: client.url_to_markdown(u), concurrency=2)
            self.assertEqual([r["url"] for r in out], urls)
            self.assertLessEqual(max_seen, 2)

            async def failing(n: int) -> int:
                if n == 2:
                    raise RuntimeError("boom")
                return n

            with self.assertRaisesRegex(RuntimeError, "boom"):
                await client.batch([1, 2, 3], failing, concurrency=2)

        asyncio.run(run())

        sync_client = SporkClient("spork_live_123", opener=lambda req, t: (200, {}, b"{}"))
        with self.assertRaisesRegex(RuntimeError, "sync_boom"):
            sync_client.batch([1, 2, 3], lambda n: (_ for _ in ()).throw(RuntimeError("sync_boom")) if n == 2 else n, concurrency=2)

    def test_11_webhook_signature_rotated_utf8_and_fuzz(self) -> None:
        import base64

        raw_key = secrets.token_bytes(32)
        secret = f"whsec_{base64.b64encode(raw_key).decode('ascii')}"
        wh_id = "dlv_0123456789abcdef01234567"
        body = '{"event":"job.succeeded","text":"café 🚀 日本語"}'
        now = 1760000000
        sig = base64.b64encode(
            hmac.new(raw_key, f"{wh_id}.{now}.{body}".encode("utf-8"), hashlib.sha256).digest()
        ).decode("ascii")
        old = base64.b64encode(secrets.token_bytes(32)).decode("ascii")

        def hdrs(sig_hdr: str, ts_val: str = str(now), id_val: str = wh_id) -> dict[str, str]:
            return {"Webhook-Id": id_val, "Webhook-Timestamp": ts_val, "Webhook-Signature": sig_hdr}

        self.assertTrue(verify_webhook_signature(body, hdrs(f"v1,{sig}"), secret, now_sec=now + 300))
        self.assertTrue(verify_webhook_signature(body, hdrs(f"v1,{sig}"), secret, now_sec=now - 300))
        self.assertTrue(verify_webhook_signature(body, hdrs(f"v1,{old} v1,{sig}"), secret, now_sec=now))
        # Legacy whsec_spork_* UTF-8 fallback
        legacy_secret = "whsec_spork_legacy_secret"
        legacy_sig = base64.b64encode(
            hmac.new(legacy_secret.encode("utf-8"), f"{wh_id}.{now}.{body}".encode("utf-8"), hashlib.sha256).digest()
        ).decode("ascii")
        self.assertTrue(verify_webhook_signature(body, hdrs(f"v1,{legacy_sig}"), legacy_secret, now_sec=now))

        self.assertFalse(verify_webhook_signature(body, hdrs(f"v1,{sig}"), secret, now_sec=now + 301))
        self.assertFalse(verify_webhook_signature(body, hdrs(f"v1,{sig}"), secret, now_sec=now - 301))
        self.assertFalse(verify_webhook_signature(body + " ", hdrs(f"v1,{sig}"), secret, now_sec=now))
        many = " ".join(f"v1,{old}" for _ in range(5))
        self.assertFalse(verify_webhook_signature(body, hdrs(f"{many} v1,{sig}"), secret, now_sec=now))
        for _ in range(200):
            fuzz = secrets.token_urlsafe(32)
            self.assertFalse(verify_webhook_signature(body, hdrs(fuzz), secret, now_sec=now))

    def test_12_refuses_302_redirect_without_leaking_auth(self) -> None:
        trap_hits = 0

        class TrapHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                nonlocal trap_hits
                trap_hits += 1
                self.send_response(200)
                self.end_headers()

            def log_message(self, *args) -> None:
                pass

        trap = http.server.HTTPServer(("127.0.0.1", 0), TrapHandler)
        trap_url = f"http://127.0.0.1:{trap.server_port}/steal"

        class RedirectHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(302)
                self.send_header("Location", trap_url)
                self.end_headers()

            def log_message(self, *args) -> None:
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), RedirectHandler)
        t1 = threading.Thread(target=trap.serve_forever, daemon=True)
        t2 = threading.Thread(target=srv.serve_forever, daemon=True)
        t1.start()
        t2.start()
        try:
            client = SporkClient("spork_live_secret", base_url=f"http://127.0.0.1:{srv.server_port}", max_retries=2)
            with self.assertRaises(SporkApiError) as ctx:
                client.get_balance()
            self.assertEqual(ctx.exception.status, 302)
            self.assertEqual(trap_hits, 0)
        finally:
            srv.shutdown()
            srv.server_close()
            trap.shutdown()
            trap.server_close()

    def test_13_unicode_webhook_guard_path_upload_context_mgr_and_batch_settled(self) -> None:
        import base64

        # Unicode superscript digit '²' must return False, NEVER raise ValueError
        self.assertFalse(
            verify_webhook_signature(
                "{}",
                {"webhook-id": "dlv_1", "webhook-timestamp": "²", "webhook-signature": "v1," + base64.b64encode(b"0" * 32).decode("ascii")},
                "whsec_" + base64.b64encode(b"x" * 32).decode("ascii"),
            )
        )

        raw_key = secrets.token_bytes(32)
        secret = "whsec_" + base64.b64encode(raw_key).decode("ascii")
        wh_id = "dlv_evt_77"
        now = 1760000000
        body = '{"id":"dlv_evt_77","event":"job.succeeded","timestamp":"2025-10-09T08:53:20.000Z","data":{"job_id":"job_77","status":"succeeded","credits_used":2}}'
        sig = base64.b64encode(hmac.new(raw_key, f"{wh_id}.{now}.{body}".encode(), hashlib.sha256).digest()).decode("ascii")
        evt = construct_webhook_event(
            body,
            {"webhook-id": wh_id, "webhook-timestamp": str(now), "webhook-signature": f"v1,{sig}"},
            secret,
            now_sec=now,
        )
        self.assertEqual(evt["data"]["job_id"], "job_77")
        with self.assertRaises(SporkError):
            construct_webhook_event(body, None, secret)

        # Path & BytesIO file upload with automatic filename + MIME inference + redacted repr
        seen_ct = ""
        seen_body = b""

        def fake_open(req, timeout):
            nonlocal seen_ct, seen_body
            seen_ct = req.get_header("Content-type") or ""
            seen_body = req.data or b""
            return 200, {}, b'{"job_id":"job_path","credits_used":1}'

        with tempfile.TemporaryDirectory() as td:
            p = pathlib.Path(td) / "shoe.jpg"
            p.write_bytes(b"JPGDATA")
            with SporkClient("spork_live_secret_xyz", opener=fake_open) as client:
                self.assertNotIn("spork_live_secret_xyz", repr(client))
                client.remove_background_file(p)
                self.assertIn('filename="shoe.jpg"', seen_body.decode("latin1"))
                self.assertIn("Content-Type: image/jpeg", seen_body.decode("latin1"))

                client.remove_background_file(io.BytesIO(b"PNGDATA"), "cut.png")
                self.assertIn("Content-Type: image/png", seen_body.decode("latin1"))

                settled = client.batch(
                    [1, 2, 3],
                    lambda n: (_ for _ in ()).throw(RuntimeError("bad")) if n == 2 else n * 10,
                    concurrency=2,
                    return_exceptions=True,
                )
                self.assertEqual(settled[0], 10)
                self.assertIsInstance(settled[1], RuntimeError)
                self.assertEqual(settled[2], 30)

        async def check_async() -> None:
            async with AsyncSporkClient("spork_live_secret_xyz") as ac:
                self.assertNotIn("spork_live_secret_xyz", repr(ac))
                self.assertTrue(len(AsyncSporkClient.new_idempotency_key()) >= 32)
                async def work(n: int) -> int:
                    if n == 2:
                        raise RuntimeError("aboom")
                    return n * 10
                out = await ac.batch([1, 2, 3], work, concurrency=2, return_exceptions=True)
                self.assertEqual(out[0], 10)
                self.assertIsInstance(out[1], RuntimeError)
                self.assertEqual(out[2], 30)

        asyncio.run(check_async())

    def test_14_ephyra_parity_503_retry_after_strict_webhook_and_crlf_guards(self) -> None:
        # Constructor rejects control chars in api_key and base_url
        with self.assertRaises(ValueError):
            SporkClient("spork_live_abc\r\nX-Evil: 1")
        with self.assertRaises(ValueError):
            SporkClient("spork_live_abc\x00null")
        with self.assertRaises(ValueError):
            SporkClient("spork_live_abc", base_url="https://api.spork.run\r\n")

        # 503 with Retry-After > 30s must bail immediately without sleeping (sync + async)
        sync_calls = 0

        def fake_503(_req, _timeout):
            nonlocal sync_calls
            sync_calls += 1
            return 503, {"retry-after": "86400"}, b'{"error":"service_maintenance","message":"maintenance"}'

        c = SporkClient("spork_live_abc", max_retries=2, opener=fake_503)
        t0 = time.monotonic()
        with self.assertRaises(SporkApiError) as ctx:
            c.get_balance()
        self.assertEqual(ctx.exception.status, 503)
        self.assertEqual(ctx.exception.retry_after_seconds, 86400.0)
        self.assertEqual(sync_calls, 1)
        self.assertLess(time.monotonic() - t0, 2.0)

        async def check_async_503() -> None:
            async_calls = 0

            async def fake_async_503(_m, _u, _h, _d, _t):
                nonlocal async_calls
                async_calls += 1
                return 503, {"retry-after": "inf"}, b'{"error":"service_maintenance"}'

            ac = AsyncSporkClient("spork_live_abc", max_retries=1, transport=fake_async_503)
            with self.assertRaises(SporkApiError) as actx:
                await ac.get_balance()
            self.assertEqual(actx.exception.status, 503)
            self.assertIsNone(actx.exception.retry_after_seconds)
            self.assertGreaterEqual(async_calls, 1)

            async_huge_calls = 0

            async def fake_async_huge(_m, _u, _h, _d, _t):
                nonlocal async_huge_calls
                async_huge_calls += 1
                return 503, {"retry-after": "86400"}, b'{"error":"service_maintenance"}'

            ac2 = AsyncSporkClient("spork_live_abc", max_retries=2, transport=fake_async_huge)
            with self.assertRaises(SporkApiError):
                await ac2.get_balance()
            self.assertEqual(async_huge_calls, 1)

        asyncio.run(check_async_503())

        # Strict webhook-timestamp: reject missing id, malformed ts, + prefix, and ts=0
        import base64

        raw_key = secrets.token_bytes(32)
        secret = f"whsec_{base64.b64encode(raw_key).decode('ascii')}"
        wh_id = "dlv_strict_1"
        now = 1760000000
        body = '{"event":"job.succeeded"}'
        sig = base64.b64encode(hmac.new(raw_key, f"{wh_id}.{now}.{body}".encode(), hashlib.sha256).digest()).decode("ascii")
        self.assertFalse(verify_webhook_signature(body, {"webhook-id": "", "webhook-timestamp": str(now), "webhook-signature": f"v1,{sig}"}, secret, now_sec=now))
        self.assertFalse(verify_webhook_signature(body, {"webhook-id": wh_id, "webhook-timestamp": "bad", "webhook-signature": f"v1,{sig}"}, secret, now_sec=now))
        self.assertFalse(verify_webhook_signature(body, {"webhook-id": wh_id, "webhook-timestamp": f"+{now}", "webhook-signature": f"v1,{sig}"}, secret, now_sec=now))
        self.assertFalse(verify_webhook_signature(body, {"webhook-id": wh_id, "webhook-timestamp": "0", "webhook-signature": f"v1,{sig}"}, secret, now_sec=0))
        # v0.2.0 hardening: WSGI HTTP_WEBHOOK_* headers, bool guards, unsafe id, and >4096 sig header
        self.assertTrue(verify_webhook_signature(body, {"HTTP_WEBHOOK_ID": wh_id, "HTTP_WEBHOOK_TIMESTAMP": str(now), "HTTP_WEBHOOK_SIGNATURE": f"v1,{sig}"}, secret, now_sec=now))
        self.assertFalse(verify_webhook_signature(body, {"webhook-id": wh_id, "webhook-timestamp": str(now), "webhook-signature": f"v1,{sig}"}, secret, tolerance_seconds=True, now_sec=now))  # type: ignore[arg-type]
        self.assertFalse(verify_webhook_signature(body, {"webhook-id": "dlv_bad id", "webhook-timestamp": str(now), "webhook-signature": f"v1,{sig}"}, secret, now_sec=now))
        self.assertFalse(verify_webhook_signature(body, {"webhook-id": wh_id, "webhook-timestamp": str(now), "webhook-signature": f"v1,{sig} " + ("x" * 4100)}, secret, now_sec=now))


class _WerkzeugLikeHeaders:
    """Mimics Flask/Werkzeug ``request.headers``: dict-like ``.items()`` but not a ``collections.abc.Mapping``."""

    def __init__(self, pairs: list[tuple[str, str]]) -> None:
        self._pairs = pairs

    def __len__(self) -> int:
        return len(self._pairs)

    def items(self):
        return iter(self._pairs)


class TestApiParity(unittest.TestCase):
    def test_webhook_accepts_non_mapping_headers_and_real_envelope(self) -> None:
        import base64

        raw_key = secrets.token_bytes(32)
        secret = f"whsec_{base64.b64encode(raw_key).decode('ascii')}"
        now = 1760000000
        body = json.dumps(
            {"id": "dlv_1", "event": "job.succeeded", "timestamp": "2025-10-09T08:53:20.000Z", "data": {"tool": "screenshot", "job_id": "job_1"}}
        )
        sig = base64.b64encode(hmac.new(raw_key, f"dlv_1.{now}.{body}".encode(), hashlib.sha256).digest()).decode("ascii")
        headers = _WerkzeugLikeHeaders([("Webhook-Id", "dlv_1"), ("Webhook-Timestamp", str(now)), ("Webhook-Signature", f"v1,{sig}")])
        self.assertTrue(verify_webhook_signature(body, headers, secret, now_sec=now))
        event = construct_webhook_event(body, headers, secret, now_sec=now)
        self.assertEqual((event["id"], event["event"], event["data"]["job_id"]), ("dlv_1", "job.succeeded", "job_1"))
        self.assertFalse(verify_webhook_signature(body, _WerkzeugLikeHeaders([]), secret, now_sec=now))
        self.assertFalse(verify_webhook_signature(body, object(), secret, now_sec=now))  # type: ignore[arg-type]

    def test_binary_and_raw_results_expose_billing_headers(self) -> None:
        hdrs = {
            "content-type": "image/png",
            "x-job-id": "job_b",
            "x-credits-charged": "2",
            "x-credits-remaining": "998",
            "x-result-url": "https://cdn.example/r.png",
            "idempotent-replayed": "true",
            "x-partial-load": "true",
        }
        client = SporkClient("spork_live_123", opener=lambda req, t: (200, hdrs, b"\x89PNG"))
        res = client.screenshot_binary(url="https://example.com")
        self.assertIsInstance(res, BinaryResult)
        self.assertEqual((res.credits_charged, res.credits_remaining, res.idempotent_replay), (2, 998, True))
        self.assertTrue(res.partial_load)
        raw = client.transcribe_raw(audio_url="https://example.com/a.mp3", response_format="vtt")
        self.assertEqual((raw.result_url, raw.credits_remaining, raw.idempotent_replay), ("https://cdn.example/r.png", 998, True))

        bare = SporkClient("spork_live_123", opener=lambda req, t: (200, {"x-credits-charged": "1"}, b"x")).html_to_pdf_binary(html="<p>x</p>")
        self.assertIsNone(bare.credits_remaining)
        self.assertFalse(bare.idempotent_replay)
        self.assertFalse(bare.partial_load)

    def test_secondary_multipart_files_and_str_paths(self) -> None:
        seen: list[bytes] = []

        def fake_open(req, timeout):
            seen.append(req.data or b"")
            return 200, {"content-type": "image/png"}, json.dumps({"job_id": "j"}).encode()

        client = SporkClient("spork_live_123", opener=fake_open)
        with tempfile.TemporaryDirectory() as tmp:
            img_path = os.path.join(tmp, "shoe.png")
            with open(img_path, "wb") as fh:
                fh.write(b"\x89PNGshoe")
            client.remove_background_file(img_path, bg_image_file=b"\xff\xd8bg", crop=True)
            client.image_transform_file_binary(img_path, watermark_file=io.BytesIO(b"\x89PNGwm"), watermark_position="tile")
            client.image_transform_file(b"\x89PNG", "a.png")

            async def run_async() -> bytes:
                captured: list[bytes] = []

                async def transport(method, url, headers, data, timeout):
                    captured.append(data or b"")
                    return 200, {}, b'{"job_id": "j"}'

                ac = AsyncSporkClient("spork_live_123", transport=transport)
                await ac.remove_background_file_binary(img_path, bg_image_file=img_path)
                return captured[0]

            async_body = asyncio.run(run_async()).decode("latin1")

        bg = seen[0].decode("latin1")
        self.assertIn('name="image_file"; filename="shoe.png"', bg)
        self.assertIn("\x89PNGshoe", bg)
        self.assertIn('name="bg_image_file"; filename="upload"', bg)
        self.assertIn('name="crop"\r\n\r\ntrue', bg)
        wm = seen[1].decode("latin1")
        self.assertIn('name="watermark_file"', wm)
        self.assertIn("\x89PNGwm", wm)
        self.assertNotIn("watermark_file", seen[2].decode("latin1"))
        self.assertNotIn("bg_image_file", seen[2].decode("latin1"))
        self.assertIn('name="bg_image_file"; filename="shoe.png"', async_body)
        with self.assertRaises(TypeError):
            client.image_transform_file(12345)  # type: ignore[arg-type]

    def test_billing_endpoints_sync_and_async(self) -> None:
        calls: list[tuple[str, str, dict]] = []

        def fake_open(req, timeout):
            body = json.loads(req.data.decode()) if req.data else {}
            calls.append((req.get_method(), req.full_url, body))
            if req.full_url.endswith("/subscriptions"):
                return 200, {}, b'{"subscriptions": []}'
            if req.full_url.endswith("/portal"):
                return 200, {}, b'{"portal_url": "https://billing.stripe.com/p/x"}'
            return 200, {}, b'{"checkout_url": "https://checkout.stripe.com/c/x", "session_id": "cs_1", "pack_id": "2k", "credits": 2000, "price_usd": 10}'

        client = SporkClient("spork_live_123", opener=fake_open)
        self.assertEqual(client.list_billing_subscriptions()["subscriptions"], [])
        co = client.create_billing_checkout(success_url="https://a.example/ok", cancel_url="https://a.example/no", pack_id="2k")
        self.assertEqual(co["session_id"], "cs_1")
        self.assertEqual(client.create_billing_portal(return_url="https://a.example/")["portal_url"], "https://billing.stripe.com/p/x")
        self.assertEqual(calls[0][:2], ("GET", "https://api.spork.run/v1/billing/subscriptions"))
        self.assertEqual(calls[1], ("POST", "https://api.spork.run/v1/billing/checkout", {"success_url": "https://a.example/ok", "cancel_url": "https://a.example/no", "pack_id": "2k"}))
        self.assertEqual(calls[2], ("POST", "https://api.spork.run/v1/billing/portal", {"return_url": "https://a.example/"}))

        async def run_async() -> list[tuple[str, str]]:
            seen: list[tuple[str, str]] = []

            async def transport(method, url, headers, data, timeout):
                seen.append((method, url))
                return 200, {}, b'{"subscriptions": [], "portal_url": "p", "checkout_url": "c"}'

            ac = AsyncSporkClient("spork_live_123", transport=transport)
            await ac.list_billing_subscriptions()
            await ac.create_billing_checkout(success_url="https://a/", cancel_url="https://a/", plan_id="starter")
            await ac.create_billing_portal(return_url="https://a/")
            return seen

        self.assertEqual(
            [u for _, u in asyncio.run(run_async())],
            [f"https://api.spork.run/v1/billing/{p}" for p in ("subscriptions", "checkout", "portal")],
        )

    def test_http_client_exceptions_become_transport_errors(self) -> None:
        attempts = 0

        def flaky(req, timeout):
            nonlocal attempts
            attempts += 1
            raise http.client.IncompleteRead(b"partial")

        client = SporkClient("spork_live_123", max_retries=1, opener=flaky)
        with self.assertRaises(SporkTransportError):
            client.get_balance()
        self.assertEqual(attempts, 2)

    def test_non_json_2xx_keeps_raw_body(self) -> None:
        client = SporkClient("spork_live_123", opener=lambda req, t: (200, {}, b"<html>proxy</html>"))
        with self.assertRaises(SporkApiError) as ctx:
            client.get_balance()
        self.assertEqual(ctx.exception.code, "invalid_response")
        self.assertEqual(ctx.exception.raw_body, "<html>proxy</html>")


if __name__ == "__main__":
    unittest.main()
