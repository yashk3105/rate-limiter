"""T-004: the shared limit against a real Redis server. For the user to run.

Skipped unless RATE_LIMITER_REDIS_URL is set, for example:
    RATE_LIMITER_REDIS_URL=redis://localhost:6379/0 python -m unittest discover -s tests -v
It writes keys under its own unique prefix and deletes only those.
"""
import os
import sys
import threading
import unittest
import uuid
from pathlib import Path

URL = os.environ.get("RATE_LIMITER_REDIS_URL")
if not URL:
    raise unittest.SkipTest("NOT RUN: set RATE_LIMITER_REDIS_URL to use a real Redis server")
try:
    import redis  # noqa: F401
except ImportError as missing:
    raise unittest.SkipTest(f"NOT RUN: {missing}")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))


class RealRedis(unittest.TestCase):
    def test_two_limiters_and_many_threads_allow_exactly_the_capacity(self):
        from redis_token_bucket import RedisTokenBucket, connect

        prefix = f"ratelimit-test-{uuid.uuid4().hex}"
        clients = [connect(URL, timeout=5) for _ in range(2)]
        clients[0].ping()
        self.addCleanup(clients[0].delete, f"{prefix}:a")
        # No clock: the server's time. So slow a rate adds no token during the test.
        limiters = [RedisTokenBucket(c, 50, 1e-6, prefix=prefix) for c in clients]
        allowed, errors = [], []

        def work(index):
            try:
                for _ in range(20):
                    if limiters[index % 2].allow("a").allowed:
                        allowed.append(1)
            except BaseException as error:
                errors.append(error)

        threads = [threading.Thread(target=work, args=(i,), daemon=True) for i in range(16)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        self.assertFalse(any(t.is_alive() for t in threads), "a thread did not finish")
        self.assertEqual(errors, [])
        self.assertEqual(len(allowed), 50)
        self.assertGreater(clients[0].pttl(f"{prefix}:a"), 0)


if __name__ == "__main__":
    unittest.main()
