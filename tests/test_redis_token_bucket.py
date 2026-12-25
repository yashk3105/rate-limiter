"""Acceptance tests for T-004: one token bucket per client, shared through Redis.

The interface under test (python/redis_token_bucket.py):
    connect(url, timeout=0.2)
    RedisTokenBucket(client, capacity, refill_per_second, clock=None,
                     prefix="ratelimit", fail_open=False)
    allow(client, cost=1) -> (allowed, remaining, retry_after)

Needs requirements/dev.txt. Without those packages the whole module is skipped.
No Redis server is used: fakeredis runs the Lua script in memory.
"""
import json
import math
import sys
import threading
import unittest
from pathlib import Path

try:
    import fakeredis
    import lupa  # noqa: F401  (fakeredis needs it to run Lua)
    import redis
except ImportError as missing:
    raise unittest.SkipTest(f"Redis test packages not installed: {missing}")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))
sys.path.insert(0, str(ROOT / "tests"))

from test_limiters_shared import Contract  # noqa: E402  (only the mixin)

CASES = ROOT / "shared-cases" / "token_bucket.json"


def make_on(server, capacity=5, rate=1, **options):
    """One "server process": its own Redis client on a shared store."""
    # Imported here so that every test reports the missing module by itself.
    from redis_token_bucket import RedisTokenBucket

    return RedisTokenBucket(fakeredis.FakeRedis(server=server), capacity, rate, **options)


class RedisTokenBucketContract(Contract, unittest.TestCase):
    def build(self, limit, window, clock):
        usable = math.isfinite(window) and window > 0 and math.isfinite(limit)
        rate = limit / window if usable else window
        return make_on(fakeredis.FakeServer(), limit, rate, clock=clock)


class SharedStore(unittest.TestCase):
    def test_many_threads_over_two_limiters_allow_exactly_the_capacity(self):
        interval = sys.getswitchinterval()
        self.addCleanup(sys.setswitchinterval, interval)
        sys.setswitchinterval(1e-6)
        for turn in range(5):
            server = fakeredis.FakeServer()
            # fakeredis 2.32.1 creates a database on first use without its lock, so
            # threads that connect together can each get their own. Create it first.
            server.dbs[0]
            limiters = [make_on(server, 50, 1, clock=lambda: 100.0) for _ in range(2)]
            start = threading.Barrier(16, timeout=10)
            allowed, errors = [], []

            def work(index):
                try:
                    start.wait()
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
            self.assertEqual(len(allowed), 50, f"turn {turn}")

    def test_alternating_limiters_see_one_balance_per_client(self):
        server = fakeredis.FakeServer()
        first, second = (make_on(server, 4, 1, clock=lambda: 0.0) for _ in range(2))
        for limiter, left in ((first, 3), (second, 2), (first, 1), (second, 0)):
            self.assertEqual(tuple(limiter.allow("a")), (True, left, 0))
        self.assertEqual(tuple(first.allow("a")), (False, 0, 1.0))
        self.assertEqual(tuple(second.allow("b")), (True, 3, 0))

    def test_different_prefixes_are_separate(self):
        server = fakeredis.FakeServer()
        one = make_on(server, 2, 1, clock=lambda: 0.0, prefix="one")
        two = make_on(server, 2, 1, clock=lambda: 0.0, prefix="two")
        one.allow("a", cost=2)
        self.assertEqual(tuple(two.allow("a")), (True, 1, 0))
        keys = set(fakeredis.FakeRedis(server=server).keys())
        self.assertEqual(keys, {b"one:a", b"two:a"})


class SharedCases(unittest.TestCase):
    def test_every_token_bucket_case_passes(self):
        cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
        self.assertTrue(cases, "no cases")
        for case in cases:
            with self.subTest(case["name"]):
                now = [0.0]
                bucket = make_on(
                    fakeredis.FakeServer(),
                    case["capacity"],
                    case["refill_per_second"],
                    clock=lambda: now[0],
                )
                for step in case["steps"]:
                    now[0] = step["at"]
                    result = bucket.allow(step["client"], cost=step.get("cost", 1))
                    self.assertIs(result.allowed, step["allowed"])
                    self.assertEqual(result.remaining, step["remaining"])
                    if step["retry_after"] is None:
                        self.assertIsNone(result.retry_after)
                    else:
                        self.assertAlmostEqual(result.retry_after, step["retry_after"], places=6)


class ServerTime(unittest.TestCase):
    def test_without_a_clock_a_burst_is_allowed_then_refused_and_the_key_expires(self):
        server = fakeredis.FakeServer()
        bucket = make_on(server, 3, 0.001)
        for left in (2, 1, 0):
            self.assertEqual(tuple(bucket.allow("a")), (True, left, 0))
        refused = bucket.allow("a")
        self.assertFalse(refused.allowed)
        self.assertGreater(refused.retry_after, 0)
        self.assertLessEqual(refused.retry_after, 1000)
        # Empty, so full again in about 3000 s: the key must live at least that long.
        ttl = fakeredis.FakeRedis(server=server).pttl("ratelimit:a")
        self.assertGreater(ttl, 2_990_000)
        self.assertLessEqual(ttl, 3_002_000)


class RedisDown(unittest.TestCase):
    def check_down(self, expected, **options):
        server = fakeredis.FakeServer()
        bucket = make_on(server, 5, 1, clock=lambda: 0.0, **options)
        bucket.allow("a")
        server.connected = False
        with self.assertLogs(level="WARNING"):
            self.assertEqual(tuple(bucket.allow("a")), expected)
        server.connected = True
        self.assertEqual(tuple(bucket.allow("a")), (True, 3, 0))

    def test_refuses_by_default(self):
        self.check_down((False, 0, 1.0))

    def test_allows_when_told_to_fail_open(self):
        self.check_down((True, 0, 0), fail_open=True)


class StubClient:
    """Offers only register_script, so every Redis call is counted here."""

    def __init__(self, error=None):
        self.error = error
        self.calls = 0

    def register_script(self, script):
        def run(*args, **kwargs):
            self.calls += 1
            raise self.error

        return run


class Errors(unittest.TestCase):
    def make(self, error, **options):
        from redis_token_bucket import RedisTokenBucket

        stub = StubClient(error)
        options.setdefault("clock", lambda: 0.0)
        return RedisTokenBucket(stub, 5, 1, **options), stub

    def test_a_lost_reply_is_never_sent_again(self):
        for error in (redis.exceptions.TimeoutError, redis.exceptions.ConnectionError):
            for fail_open in (False, True):
                with self.subTest(error=error.__name__, fail_open=fail_open):
                    bucket, stub = self.make(error("down"), fail_open=fail_open)
                    for calls in (1, 2):
                        self.assertIs(bucket.allow("a").allowed, fail_open)
                        self.assertEqual(stub.calls, calls)

    def test_bad_setup_and_other_errors_reach_the_caller(self):
        errors = (
            redis.exceptions.AuthenticationError,
            redis.exceptions.AuthorizationError,
            redis.exceptions.ResponseError,
            RuntimeError,
        )
        for error in errors:
            for fail_open in (False, True):
                with self.subTest(error=error.__name__, fail_open=fail_open):
                    bucket, stub = self.make(error("no"), fail_open=fail_open)
                    with self.assertRaises(error):
                        bucket.allow("a")
                    self.assertEqual(stub.calls, 1)

    def test_bad_input_is_refused_before_redis_is_called(self):
        down = redis.exceptions.ConnectionError("down")
        bucket, stub = self.make(down, fail_open=True)
        for cost in (0, -1, float("nan"), float("inf")):
            with self.subTest(cost=cost), self.assertRaises(ValueError):
                bucket.allow("a", cost=cost)
        for client in (1, b"a", None):
            with self.subTest(client=client), self.assertRaises(TypeError):
                bucket.allow(client)
        bad_clock, clock_stub = self.make(down, fail_open=True, clock=lambda: float("nan"))
        with self.assertRaises(ValueError):
            bad_clock.allow("a")
        self.assertEqual((stub.calls, clock_stub.calls), (0, 0))


class Connect(unittest.TestCase):
    def check(self, client, timeout):
        options = client.connection_pool.connection_kwargs
        self.assertEqual(options.get("socket_timeout"), timeout)
        self.assertEqual(options.get("socket_connect_timeout"), timeout)
        self.assertFalse(options.get("retry_on_timeout", False))
        self.assertEqual(options["retry"]._retries, 0)

    def test_sets_both_timeouts_and_never_retries(self):
        from redis_token_bucket import connect

        self.check(connect("redis://localhost:6379/0"), 0.2)
        self.check(connect("redis://localhost:6379/0", timeout=1.5), 1.5)


if __name__ == "__main__":
    unittest.main()
