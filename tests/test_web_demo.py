"""Acceptance tests for T-006: the web demo. Needs FastAPI (not httpx or a server)."""
import asyncio
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def get(app, path, host="10.0.0.1"):
    """Send one GET straight to the ASGI app. Returns (status, headers)."""
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "GET", "scheme": "http", "path": path, "raw_path": path.encode(),
        "root_path": "", "query_string": b"", "headers": [(b"host", b"test")],
        "client": (host, 50000), "server": ("test", 80),
    }
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    headers = {k.decode().lower(): v.decode() for k, v in start["headers"]}
    return start["status"], headers


class WebDemo(unittest.TestCase):
    def setUp(self):
        # Imported here so that every test reports the missing module by itself.
        from web_demo import create_app
        from token_bucket import TokenBucket

        self.clock = FakeClock()
        # One request, then one more every 2.5 seconds.
        self.app = create_app(TokenBucket(capacity=1, refill_per_second=0.4, clock=self.clock))

    def test_request_within_the_limit_is_allowed(self):
        status, headers = get(self.app, "/limited")
        self.assertEqual(status, 200)
        self.assertNotIn("retry-after", headers)

    def test_request_over_the_limit_gets_429_with_retry_after(self):
        get(self.app, "/limited")
        status, headers = get(self.app, "/limited")
        self.assertEqual(status, 429)
        # Whole seconds, as HTTP requires, rounded up so that waiting is enough.
        self.assertEqual(headers.get("retry-after"), "3")

        self.clock.now = 3.0
        self.assertEqual(get(self.app, "/limited")[0], 200)


if __name__ == "__main__":
    unittest.main()
