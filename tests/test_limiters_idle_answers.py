"""QA for T-003: forgetting idle clients must not loosen or change the limit."""
import random
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))

from sliding_window import SlidingWindow
from token_bucket import TokenBucket

# Both allow 5 at once and give it all back within 10 seconds.
BUILDERS = (
    lambda clock: TokenBucket(capacity=5, refill_per_second=0.5, clock=clock),
    lambda clock: SlidingWindow(limit=5, window_seconds=10, clock=clock),
)


class ForgettingClients(unittest.TestCase):
    def test_answers_match_a_limiter_that_forgets_nobody(self):
        for build in BUILDERS:
            for start in (0.0, 1.8e9):
                rng = random.Random(1)
                now = [start]
                forgets, keeps = build(lambda: now[0]), build(lambda: now[0])
                keeps._idle.sweep = lambda now: None
                for step in range(20000):
                    now[0] += rng.choice((0, 0, 0.1, 0.7, 2.0, 11.0))
                    client, cost = rng.randrange(8), rng.choice((0.1, 1, 2.5, 5, 6))
                    self.assertEqual(
                        forgets.allow(client, cost), keeps.allow(client, cost), (start, step)
                    )
                self.assertLess(forgets.client_count(), keeps.client_count() + 1)

    def test_a_clock_going_backwards_never_allows_extra(self):
        """Measured on the time the limiter records for the client, which must not
        go back even across forgetting: at most 5 at once plus 0.5 a second for the
        bucket, and at most 5 in any 10 seconds for the window. Clock readings can
        differ from that time after a jump back (see "Idle clients" in the README)."""
        recorded = (lambda l, c: l._buckets[c][1], lambda l, c: l._logs[c].latest)
        for kind, build in enumerate(BUILDERS):
            rng = random.Random(2)
            now = [0.0]
            limiter = build(lambda: now[0])
            latest, taken = {}, {}
            for step in range(20000):
                now[0] += rng.choice((0, 0.5, 2.0, 11.0, -1.0, -12.0))
                client = rng.randrange(6)
                allowed = limiter.allow(client).allowed
                high = recorded[kind](limiter, client)
                self.assertGreaterEqual(high, latest.get(client, high), step)
                latest[client] = high
                if not allowed:
                    continue
                calls = taken.setdefault(client, [])
                calls.append(high)
                for count, start in enumerate(reversed(calls[-60:]), 1):
                    if kind == 0:
                        self.assertLessEqual(count, 5 + 0.5 * (high - start) + 1e-6, step)
                    elif high - start < 10:
                        self.assertLessEqual(count, 5, step)


if __name__ == "__main__":
    unittest.main()
