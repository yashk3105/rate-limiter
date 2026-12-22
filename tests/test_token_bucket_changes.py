"""Acceptance tests for the changes asked on T-001: exact waits and non-finite values."""
import math
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from token_bucket import TokenBucket  # noqa: E402

CLOCKS = (0.0, 1e6, 1.8e9)
RATES = (100 / 60, 1, 1000)
NOT_FINITE = (float("nan"), float("inf"), float("-inf"))


def make(capacity, rate, start):
    now = [start]
    return TokenBucket(capacity=capacity, refill_per_second=rate, clock=lambda: now[0]), now


class ExactWait(unittest.TestCase):
    def test_waiting_exactly_retry_after_is_allowed(self):
        for base in CLOCKS:
            for rate in RATES:
                with self.subTest(clock=base, rate=rate):
                    rng = random.Random(1)
                    refused = 0
                    for _ in range(1000):
                        bucket, now = make(5, rate, base + rng.random() * 100)
                        bucket.allow("a", cost=5)
                        now[0] += rng.random() / rate  # part of a token is back
                        first = bucket.allow("a")
                        if first.allowed:
                            continue
                        now[0] += first.retry_after
                        refused += not bucket.allow("a").allowed
                    self.assertEqual(refused, 0, "refused after waiting exactly retry_after")

    def test_waiting_less_than_retry_after_is_still_refused(self):
        # 10 microseconds is far more than the clock's precision, even at 1.8e9.
        for base in CLOCKS:
            for rate in RATES:
                with self.subTest(clock=base, rate=rate):
                    bucket, now = make(5, rate, base)
                    bucket.allow("a", cost=5)
                    wait = bucket.allow("a").retry_after
                    self.assertAlmostEqual(wait, 1 / rate, delta=1e-5)
                    now[0] += wait - 1e-5
                    self.assertFalse(bucket.allow("a").allowed)


class NeverOverTheLimit(unittest.TestCase):
    def test_total_allowed_stays_within_capacity_plus_refill(self):
        for base in CLOCKS:
            for rate in RATES:
                with self.subTest(clock=base, rate=rate):
                    rng = random.Random(2)
                    bucket, now = make(5, rate, base)
                    taken = 0
                    wait = 0
                    for _ in range(20000):
                        # Wait exactly as told, a little less, or not at all.
                        now[0] += rng.choice((wait, wait, wait * 0.999, max(0, wait - 1e-6), 0))
                        result = bucket.allow("a")
                        taken += result.allowed
                        wait = result.retry_after
                        # Slack for one rounding of the clock, which must not add up over calls.
                        limit = 5 + rate * (now[0] - base) + rate * 2 * math.ulp(now[0]) + 1e-6
                        self.assertLessEqual(taken, limit)


class NotFinite(unittest.TestCase):
    def test_capacity_must_be_finite(self):
        for value in NOT_FINITE:
            with self.subTest(capacity=value):
                with self.assertRaises(ValueError):
                    TokenBucket(capacity=value, refill_per_second=1, clock=lambda: 0.0)

    def test_refill_per_second_must_be_finite(self):
        for value in NOT_FINITE:
            with self.subTest(refill_per_second=value):
                with self.assertRaises(ValueError):
                    TokenBucket(capacity=5, refill_per_second=value, clock=lambda: 0.0)

    def test_cost_must_be_finite_and_a_refusal_takes_nothing(self):
        for value in NOT_FINITE:
            with self.subTest(cost=value):
                bucket, _ = make(5, 1, 0.0)
                with self.assertRaises(ValueError):
                    bucket.allow("a", cost=value)
                self.assertEqual(bucket.allow("a").remaining, 4)

    def test_readme_says_so(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8").lower()
        self.assertIn("nan", text)
        self.assertIn("infinit", text)


if __name__ == "__main__":
    unittest.main()
