"""Rounding and invalid arguments, beyond the acceptance tests."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))

from token_bucket import TokenBucket  # noqa: E402


class Rounding(unittest.TestCase):
    def test_many_small_refills_still_add_up_to_a_token(self):
        now = [0.0]
        bucket = TokenBucket(capacity=1, refill_per_second=0.1, clock=lambda: now[0])
        bucket.allow("a")
        for second in range(1, 10):
            now[0] = float(second)
            self.assertFalse(bucket.allow("a").allowed)
        now[0] = 10.0
        self.assertTrue(bucket.allow("a").allowed)


class InvalidArguments(unittest.TestCase):
    def test_capacity_and_rate_must_be_above_zero(self):
        for capacity, rate in ((0, 1), (-1, 1), (1, 0), (1, -1)):
            with self.subTest(capacity=capacity, rate=rate):
                with self.assertRaises(ValueError):
                    TokenBucket(capacity=capacity, refill_per_second=rate, clock=lambda: 0)

    def test_cost_must_be_above_zero(self):
        bucket = TokenBucket(capacity=1, refill_per_second=1, clock=lambda: 0)
        for cost in (0, -1):
            with self.subTest(cost=cost):
                with self.assertRaises(ValueError):
                    bucket.allow("a", cost=cost)


if __name__ == "__main__":
    unittest.main()
