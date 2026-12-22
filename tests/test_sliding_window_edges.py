"""QA edge checks for the sliding window (T-002)."""
import math
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))

from sliding_window import SlidingWindow  # noqa: E402
from token_bucket import TokenBucket  # noqa: E402


def make(limit, window, start=0.0):
    now = [start]
    return SlidingWindow(limit, window, lambda: now[0]), now


class Edges(unittest.TestCase):
    def test_a_call_expires_exactly_one_window_later(self):
        limiter, now = make(1, 10)
        limiter.allow("a")
        now[0] = math.nextafter(10, 0)
        self.assertFalse(limiter.allow("a").allowed)
        now[0] = 10.0
        self.assertTrue(limiter.allow("a").allowed)

    def test_a_bad_clock_stores_no_new_client(self):
        limiter, now = make(1, 10)
        for bad in (math.nan, math.inf, -math.inf):
            now[0] = bad
            with self.assertRaises(ValueError):
                limiter.allow("new")
        self.assertEqual(len(limiter._logs), 0)

    def test_refused_calls_do_not_grow_the_log(self):
        limiter, now = make(3, 10)
        limiter.allow("a", 4)
        self.assertEqual(len(limiter._logs["a"].entries), 0)
        limiter.allow("a", 3)
        for i in range(10000):
            now[0] = i * 0.0005
            self.assertFalse(limiter.allow("a").allowed)
        self.assertEqual(len(limiter._logs["a"].entries), 1)

    def test_a_busy_client_keeps_at_most_limit_entries(self):
        limiter, now = make(100, 60)
        most = 0
        for i in range(20000):
            now[0] = i * 0.01
            limiter.allow("a")
            most = max(most, len(limiter._logs["a"].entries))
        self.assertEqual(most, 100)

    def test_decisions_and_waits_match_a_plain_log(self):
        for seed in range(2000):
            rnd = random.Random(seed)
            limit, window = rnd.randint(1, 6), rnd.choice((1, 3, 10))
            now_at = rnd.choice((0.0, 1.8e9))
            limiter, now = make(limit, window, now_at)
            log, latest = [], -math.inf  # set by the first call, as in the limiter
            for _ in range(60):
                now_at += rnd.choice((0, 0.1, 0.3, 1, window, -2, window / 3))
                now[0] = now_at
                latest = max(latest, now_at)
                cost = rnd.randint(1, limit + 1)
                log = [(t, k) for t, k in log if latest - t < window]
                used = sum(k for _, k in log)
                result = limiter.allow("a", cost)
                self.assertEqual(result.allowed, used + cost <= limit, seed)
                if result.allowed:
                    log.append((latest, cost))
                    used += cost
                elif cost <= limit:
                    def fits(at):
                        return sum(k for t, k in log if at - t < window) + cost <= limit

                    self.assertTrue(fits(latest + result.retry_after), seed)
                    early = latest + result.retry_after - 1e-5
                    if early > latest:
                        self.assertFalse(fits(early), seed)
                else:
                    self.assertIsNone(result.retry_after)
                self.assertEqual(result.remaining, limit - used, seed)

    def test_readme_bucket_lets_through_nearly_twice_the_limit(self):
        now = [0.0]
        bucket = TokenBucket(100, 100 / 60, lambda: now[0])
        taken = 0
        for i in range(60000):
            now[0] = i * 0.001
            while bucket.allow("a").allowed:
                taken += 1
        self.assertEqual(taken, 199)


if __name__ == "__main__":
    unittest.main()
