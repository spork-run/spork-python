import asyncio
import hashlib
import hmac
import json
import unittest

from spork_run import (
    AsyncSporkClient,
    SporkApiError,
    SporkClient,
    verify_webhook_signature,
)


class TestSporkClient(unittest.TestCase):
    def test_auth_headers_and_idempotency_key(self) -> None:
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
        self.assertEqual(captured["url"], "https://api.spork.run/v1/screenshot")
        self.assertEqual(captured["headers"]["authorization"], "Bearer spork_live_123")
        self.assertEqual(captured["headers"]["idempotency-key"], "idem-1")
        self.assertTrue(captured["headers"]["x-spork-sdk"].startswith("spork-python/"))
        self.assertEqual(captured["body"]["response"], "json")

    def test_retries_429_when_auto_idempotency_enabled(self) -> None:
        calls = 0

        def fake_open(req, timeout):
            nonlocal calls
            calls += 1
            if calls == 1:
                return 429, {"retry-after": "0"}, json.dumps({"error": "concurrency_limit_exceeded", "message": "Busy"}).encode()
            return 200, {}, json.dumps({"job_id": "job_2", "markdown": "# OK", "credits_used": 1}).encode()

        client = SporkClient("spork_live_123", auto_idempotency_key=True, max_retries=2, opener=fake_open)
        out = client.url_to_markdown("https://example.com")
        self.assertEqual(calls, 2)
        self.assertEqual(out["markdown"], "# OK")

    def test_no_retry_without_idempotency_key(self) -> None:
        calls = 0

        def fake_open(req, timeout):
            nonlocal calls
            calls += 1
            return 503, {}, json.dumps({"error": "upstream_timeout", "message": "Timed out"}).encode()

        client = SporkClient("spork_live_123", max_retries=2, opener=fake_open)
        with self.assertRaises(SporkApiError) as ctx:
            client.html_to_pdf(html="<h1>Hi</h1>")
        self.assertEqual(ctx.exception.status, 503)
        self.assertEqual(ctx.exception.code, "upstream_timeout")
        self.assertEqual(calls, 1)

    def test_binary_and_delete_job(self) -> None:
        methods = []

        def fake_open(req, timeout):
            methods.append((req.get_method(), req.full_url))
            if req.get_method() == "DELETE":
                return 200, {}, json.dumps({"purged": True, "job_id": "job_9", "r2_deleted": True}).encode()
            return 200, {"content-type": "image/png", "x-job-id": "job_9", "x-credits-charged": "3"}, b"\x89PNG"

        client = SporkClient("spork_live_123", opener=fake_open)
        res = client.generate_image_binary(prompt="mug", aspect_ratio="16:9", transparent_background=True, store=False)
        self.assertEqual(res.data, b"\x89PNG")
        self.assertEqual(res.job_id, "job_9")
        self.assertEqual(res.credits_charged, 3)

        purged = client.delete_job("job_9")
        self.assertTrue(purged["purged"])
        self.assertEqual(methods[1], ("DELETE", "https://api.spork.run/v1/jobs/job_9"))

    def test_async_client_and_batch(self) -> None:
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

        asyncio.run(run())

    def test_verify_webhook_signature(self) -> None:
        secret = "whsec_secret_123"
        body = '{"event":"job.succeeded","job_id":"job_1"}'
        now = 1760000000
        sig = hmac.new(secret.encode(), f"{now}.{body}".encode(), hashlib.sha256).hexdigest()

        self.assertTrue(verify_webhook_signature(body, f"t={now},v1={sig}", secret, now_sec=now + 5))
        self.assertFalse(verify_webhook_signature(body + " ", f"t={now},v1={sig}", secret, now_sec=now + 5))
        self.assertFalse(verify_webhook_signature(body, f"t={now - 500},v1={sig}", secret, now_sec=now))


if __name__ == "__main__":
    unittest.main()
