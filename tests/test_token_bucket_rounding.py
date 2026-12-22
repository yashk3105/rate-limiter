"""Extreme sizes and repeated rounding."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))

from token_bucket import TokenBucket  # noqa: E402


class Extremes(unittest.TestCase):
    def test_exact_wait_with_large_capacity_or_fast_refill(self):
        for capacity, rate in ((1e12, 1), (1e9, 1e9), (5, 1e9), (1, 1e-6)):
            for start in (0.0, 1.8e9):
                with self.subTest(capacity=capacity, rate=rate, clock=start):
                    now = [start]
                    bucket = TokenBucket(capacity, rate, lambda: now[0])
                    bucket.allow("a", cost=capacity)
                    cost = capacity / 3
                    refused = bucket.allow("a", cost=cost)
                    self.assertFalse(refused.allowed)
                    now[0] += refused.retry_after
                    self.assertTrue(bucket.allow("a", cost=cost).allowed)

    def test_remaining_is_never_negative(self):
        now = [0.0]
        bucket = TokenBucket(1, 0.1, lambda: now[0])
        bucket.allow("a")
        for second in range(1, 11):
            now[0] = float(second)
            result = bucket.allow("a")
        self.assertTrue(result.allowed)
        self.assertEqual(result.remaining, 0)


if __name__ == "__main__":
    unittest.main()
