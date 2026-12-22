"""Acceptance tests for T-002: one suite that both limiters must pass.

The interface under test:
    TokenBucket(capacity, refill_per_second, clock)     (python/token_bucket.py)
    SlidingWindow(limit, window_seconds, clock)         (python/sliding_window.py)
    allow(client, cost=1) -> (allowed, remaining, retry_after)

Nothing here depends on how the sliding window counts, only on what both
limiters promise.
"""
import inspect
import math
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))

NOT_FINITE = (float("nan"), float("inf"), float("-inf"))
CLOCKS = (0.0, 1e6, 1.8e9)


class Contract:
    """Mixed into one TestCase per limiter. Not a TestCase, so it never runs alone."""

    def build(self, limit, window, clock):
        raise NotImplementedError

    def make(self, limit=5, window=10, start=0.0):
        now = [start]
        return self.build(limit, window, lambda: now[0]), now

    def check(self, result, allowed, remaining):
        self.assertIs(result.allowed, allowed)
        self.assertEqual(result.remaining, remaining)

    def test_burst_up_to_the_limit_then_refused(self):
        limiter, _ = self.make(limit=3)
        for left in (2, 1, 0):
            result = limiter.allow("a")
            self.check(result, True, left)
            self.assertEqual(result.retry_after, 0)
        refused = limiter.allow("a")
        self.check(refused, False, 0)
        self.assertGreater(refused.retry_after, 0)
        self.assertLessEqual(refused.retry_after, 20)  # never more than two windows

    def test_result_has_the_same_three_fields(self):
        limiter, _ = self.make(limit=3)
        allowed, remaining, retry_after = limiter.allow("a")
        self.assertEqual((allowed, remaining, retry_after), (True, 2, 0))

    def test_clients_are_separate(self):
        limiter, _ = self.make(limit=2)
        limiter.allow("a", cost=2)
        self.check(limiter.allow("b"), True, 1)
        self.check(limiter.allow("a"), False, 0)

    def test_a_refused_cost_takes_nothing(self):
        limiter, _ = self.make(limit=5)
        self.check(limiter.allow("a", cost=3), True, 2)
        self.check(limiter.allow("a", cost=4), False, 2)
        self.check(limiter.allow("a", cost=2), True, 0)

    def test_cost_over_the_limit_can_never_be_allowed(self):
        limiter, now = self.make(limit=5)
        first = limiter.allow("a", cost=6)
        self.check(first, False, 5)
        self.assertIsNone(first.retry_after)
        self.check(limiter.allow("a", cost=5), True, 0)
        now[0] = 1000.0
        later = limiter.allow("a", cost=6)
        self.check(later, False, 5)
        self.assertIsNone(later.retry_after)

    def test_the_whole_limit_is_back_after_two_idle_windows(self):
        limiter, now = self.make(limit=5, window=10)
        limiter.allow("a", cost=5)
        now[0] = 20.0
        self.check(limiter.allow("a", cost=5), True, 0)
        self.check(limiter.allow("a"), False, 0)

    def test_waiting_retry_after_is_enough_and_less_is_not(self):
        for base in CLOCKS:
            for window in (0.01, 1, 60):
                with self.subTest(clock=base, window=window):
                    rng = random.Random(1)
                    refusals = 0
                    for _ in range(200):
                        start = base + rng.random() * 100
                        limiter, now = self.make(limit=5, window=window, start=start)
                        for _ in range(8):
                            now[0] += rng.random() * window / 4
                            limiter.allow("a", cost=rng.randint(1, 3))
                        cost = rng.randint(1, 5)
                        refused = limiter.allow("a", cost=cost)
                        if refused.allowed:
                            continue
                        refusals += 1
                        at = now[0]
                        early = refused.retry_after - 1e-5
                        if early > 0:
                            now[0] = at + early
                            self.assertFalse(limiter.allow("a", cost=cost).allowed, "allowed too early")
                        now[0] = at + refused.retry_after
                        self.assertTrue(limiter.allow("a", cost=cost).allowed, "refused after retry_after")
                    self.assertGreater(refusals, 0)

    def test_a_steady_caller_stays_near_the_rate(self):
        limiter, now = self.make(limit=5, window=10)
        taken = 0
        for _ in range(2000):
            result = limiter.allow("a")
            taken += result.allowed
            self.assertLessEqual(taken, 5 * (now[0] / 10 + 2) + 1e-6)
            now[0] += result.retry_after
        self.assertGreaterEqual(taken, 500, "following retry_after must keep getting through")

    def test_a_clock_going_backwards_gives_nothing_back(self):
        limiter, now = self.make(limit=5, window=10, start=100.0)
        limiter.allow("a", cost=5)
        wait = limiter.allow("a").retry_after
        for earlier in (50.0, 0.0, 100.0):
            with self.subTest(clock=earlier):
                now[0] = earlier
                again = limiter.allow("a")
                self.check(again, False, 0)
                self.assertAlmostEqual(again.retry_after, wait, places=6)
        now[0] = 100.0 + wait
        self.assertTrue(limiter.allow("a").allowed)

    def test_bad_cost_raises_and_takes_nothing(self):
        for cost in NOT_FINITE + (0, -1):
            with self.subTest(cost=cost):
                limiter, _ = self.make(limit=5)
                with self.assertRaises(ValueError):
                    limiter.allow("a", cost=cost)
                self.check(limiter.allow("a"), True, 4)

    def test_bad_settings_raise(self):
        for bad in NOT_FINITE + (0, -1):
            for limit, window in ((bad, 10), (5, bad)):
                with self.subTest(limit=limit, window=window):
                    with self.assertRaises(ValueError):
                        self.make(limit=limit, window=window)

    def test_non_finite_clock_raises_and_changes_nothing(self):
        for bad in NOT_FINITE:
            with self.subTest(clock=bad):
                limiter, now = self.make(limit=3, window=10, start=bad)
                with self.assertRaises(ValueError):
                    limiter.allow("a")
                now[0] = 10.0
                self.check(limiter.allow("a", cost=2), True, 1)
                now[0] = bad
                with self.assertRaises(ValueError):
                    limiter.allow("a")
                now[0] = 10.0
                self.check(limiter.allow("a"), True, 0)
                self.check(limiter.allow("a"), False, 0)


class TokenBucketContract(Contract, unittest.TestCase):
    def build(self, limit, window, clock):
        from token_bucket import TokenBucket

        # `limit` per `window`. A bad window is passed on as a bad rate.
        usable = math.isfinite(window) and window > 0 and math.isfinite(limit)
        rate = limit / window if usable else window
        return TokenBucket(capacity=limit, refill_per_second=rate, clock=clock)


class SlidingWindowContract(Contract, unittest.TestCase):
    def build(self, limit, window, clock):
        # Imported here so that every test reports the missing module by itself.
        from sliding_window import SlidingWindow

        return SlidingWindow(limit=limit, window_seconds=window, clock=clock)


class SameInterface(unittest.TestCase):
    def test_allow_has_the_same_signature(self):
        from sliding_window import SlidingWindow
        from token_bucket import TokenBucket

        def parameters(cls):
            found = inspect.signature(cls.allow).parameters.values()
            return [(p.name, p.kind, p.default) for p in found]

        self.assertEqual(parameters(SlidingWindow), parameters(TokenBucket))


if __name__ == "__main__":
    unittest.main()
