"""What the sliding log promises beyond the shared contract."""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))

from sliding_window import SlidingWindow


class SlidingLog(unittest.TestCase):
    def test_never_more_than_the_limit_in_any_window(self):
        rng = random.Random(1)
        now = [0]
        limiter = SlidingWindow(limit=5, window_seconds=10, clock=lambda: now[0])
        taken = []  # (time, cost)
        for _ in range(2000):
            now[0] += rng.randint(0, 3)
            cost = rng.randint(1, 3)
            if limiter.allow("a", cost=cost).allowed:
                taken.append((now[0], cost))
            self.assertLessEqual(sum(c for t, c in taken if now[0] - t < 10), 5)

    def test_fractional_costs_fill_the_limit_and_do_not_drift(self):
        now = [0.0]
        limiter = SlidingWindow(limit=1, window_seconds=10, clock=lambda: now[0])
        for _ in range(100):
            self.assertEqual([limiter.allow("a", cost=0.1).allowed for _ in range(11)], [True] * 10 + [False])
            now[0] += 10

    def test_a_window_smaller_than_the_clock_can_show_still_limits(self):
        now = [1.8e9]
        limiter = SlidingWindow(limit=1, window_seconds=1e-9, clock=lambda: now[0])
        limiter.allow("a")
        refused = limiter.allow("a")
        self.assertFalse(refused.allowed)
        now[0] += refused.retry_after
        self.assertTrue(limiter.allow("a").allowed)


if __name__ == "__main__":
    unittest.main()
