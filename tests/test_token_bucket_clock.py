"""A clock that returns NaN or infinity."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))

from token_bucket import TokenBucket  # noqa: E402

BAD_TIMES = (float("nan"), float("inf"), float("-inf"))


class NonFiniteClock(unittest.TestCase):
    def test_a_client_seen_for_the_first_time_raises_and_still_starts_full(self):
        for bad in BAD_TIMES:
            with self.subTest(clock=bad):
                now = [bad]
                bucket = TokenBucket(2, 1, lambda: now[0])
                with self.assertRaises(ValueError):
                    bucket.allow("a")
                now[0] = 10.0
                self.assertEqual(bucket.allow("a", cost=2), (True, 0, 0))
                self.assertEqual(bucket.allow("a"), (False, 0, 1))

    def test_a_known_client_raises_and_keeps_its_tokens_and_time(self):
        for bad in BAD_TIMES:
            with self.subTest(clock=bad):
                now = [10.0]
                bucket = TokenBucket(3, 1, lambda: now[0])
                bucket.allow("a", cost=2)
                now[0] = bad
                with self.assertRaises(ValueError):
                    bucket.allow("a")
                now[0] = 11.0
                # 1 token left over plus 1 second of refill.
                self.assertEqual(bucket.allow("a", cost=2), (True, 0, 0))
                self.assertEqual(bucket.allow("a"), (False, 0, 1))


if __name__ == "__main__":
    unittest.main()
