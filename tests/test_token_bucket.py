"""Acceptance tests for T-001. Run: python -m unittest discover -s tests -v"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))
CASES = ROOT / "shared-cases" / "token_bucket.json"


class FakeClock:
    def __init__(self, now=0.0):
        self.now = now

    def __call__(self):
        return self.now


def make(capacity=5, refill_per_second=1, now=0.0):
    # Imported here so that every test reports the missing module by itself.
    from token_bucket import TokenBucket

    clock = FakeClock(now)
    return TokenBucket(capacity=capacity, refill_per_second=refill_per_second, clock=clock), clock


class Base(unittest.TestCase):
    def check(self, result, allowed, remaining, retry_after):
        self.assertIs(result.allowed, allowed)
        self.assertEqual(result.remaining, remaining)
        if retry_after is None:
            self.assertIsNone(result.retry_after)
        else:
            self.assertIsNotNone(result.retry_after)
            self.assertAlmostEqual(result.retry_after, retry_after, places=6)


class Burst(Base):
    def test_full_bucket_allows_capacity_then_refuses(self):
        bucket, _ = make(capacity=3, refill_per_second=0.5)
        for left in (2, 1, 0):
            self.check(bucket.allow("a"), True, left, 0)
        self.check(bucket.allow("a"), False, 0, 2.0)


class Refill(Base):
    def test_retry_after_is_exactly_long_enough(self):
        bucket, clock = make(capacity=2, refill_per_second=2)
        bucket.allow("a", cost=2)
        self.check(bucket.allow("a"), False, 0, 0.5)
        clock.now = 0.25
        self.check(bucket.allow("a"), False, 0, 0.25)
        clock.now = 0.5
        self.check(bucket.allow("a"), True, 0, 0)

    def test_remaining_counts_whole_tokens_and_keeps_the_fraction(self):
        bucket, clock = make(capacity=5, refill_per_second=1)
        bucket.allow("a", cost=5)
        clock.now = 2.5
        self.check(bucket.allow("a"), True, 1, 0)
        clock.now = 3.0
        self.check(bucket.allow("a", cost=2), True, 0, 0)

    def test_never_refills_past_capacity(self):
        bucket, clock = make(capacity=3)
        bucket.allow("a", cost=3)
        clock.now = 1000.0
        self.check(bucket.allow("a", cost=3), True, 0, 0)
        self.check(bucket.allow("a"), False, 0, 1.0)


class Clients(Base):
    def test_clients_do_not_share_tokens(self):
        bucket, clock = make(capacity=2)
        bucket.allow("a", cost=2)
        self.check(bucket.allow("b"), True, 1, 0)
        self.check(bucket.allow("a"), False, 0, 1.0)
        clock.now = 50.0
        self.check(bucket.allow("c", cost=2), True, 0, 0)


class Cost(Base):
    def test_cost_over_one_takes_that_many(self):
        bucket, _ = make(capacity=5)
        self.check(bucket.allow("a", cost=3), True, 2, 0)

    def test_refused_cost_takes_nothing(self):
        bucket, _ = make(capacity=5)
        bucket.allow("a", cost=3)
        self.check(bucket.allow("a", cost=4), False, 2, 2.0)
        self.check(bucket.allow("a", cost=2), True, 0, 0)

    def test_cost_larger_than_the_bucket_is_never_retryable(self):
        bucket, clock = make(capacity=5)
        self.check(bucket.allow("a", cost=6), False, 5, None)
        self.check(bucket.allow("a", cost=5), True, 0, 0)
        clock.now = 1000.0
        self.check(bucket.allow("a", cost=6), False, 5, None)


class ClockBackwards(Base):
    def test_going_back_adds_and_removes_nothing(self):
        bucket, clock = make(capacity=5, now=100.0)
        bucket.allow("a", cost=2)
        clock.now = 50.0
        self.check(bucket.allow("a"), True, 2, 0)

    def test_time_already_counted_is_not_refilled_twice(self):
        bucket, clock = make(capacity=5, now=100.0)
        bucket.allow("a", cost=5)
        clock.now = 50.0
        self.check(bucket.allow("a"), False, 0, 1.0)
        clock.now = 100.0
        self.check(bucket.allow("a"), False, 0, 1.0)
        clock.now = 101.0
        self.check(bucket.allow("a"), True, 0, 0)


class SharedCases(Base):
    def load(self):
        self.assertTrue(CASES.is_file(), f"missing {CASES.relative_to(ROOT)}")
        cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
        self.assertTrue(cases, "no cases")
        return cases

    def test_every_case_passes(self):
        for case in self.load():
            with self.subTest(case["name"]):
                self.assertTrue(case["steps"], "a case needs steps")
                bucket, clock = make(case["capacity"], case["refill_per_second"])
                for step in case["steps"]:
                    clock.now = step["at"]
                    result = bucket.allow(step["client"], cost=step.get("cost", 1))
                    self.check(result, step["allowed"], step["remaining"], step["retry_after"])

    def test_cases_cover_the_general_behaviour(self):
        cases = self.load()
        steps = [s for c in cases for s in c["steps"]]
        self.assertTrue(any(len({s["client"] for s in c["steps"]}) > 1 for c in cases), "separate clients")
        self.assertTrue(any(s.get("cost", 1) > 1 and s["allowed"] for s in steps), "cost over 1")
        self.assertTrue(any(s["retry_after"] is None for s in steps), "cost larger than the bucket")
        self.assertTrue(any(not s["allowed"] and s["retry_after"] for s in steps), "burst then refused")
        self.assertTrue(
            any(b["at"] < a["at"] for c in cases for a, b in zip(c["steps"], c["steps"][1:])),
            "clock going backwards",
        )
        self.assertTrue(
            any(
                not a["allowed"] and b["allowed"] and b["at"] > a["at"] and a["client"] == b["client"]
                for c in cases
                for a, b in zip(c["steps"], c["steps"][1:])
            ),
            "refilling: refused, then allowed later",
        )


class Readme(unittest.TestCase):
    def test_readme_explains_use_tests_and_case_format(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        for needed in (
            "TokenBucket",
            "python -m unittest discover -s tests",
            "retry_after",
            "shared-cases",
            "refill_per_second",
        ):
            with self.subTest(needed):
                self.assertTrue(needed in text, f"README.md does not mention {needed!r}")


if __name__ == "__main__":
    unittest.main()
