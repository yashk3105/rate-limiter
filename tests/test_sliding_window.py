"""Acceptance tests for T-002: what is particular to the sliding window."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))
CASES = ROOT / "shared-cases" / "sliding_window.json"


def make(limit, window_seconds, start=0.0):
    from sliding_window import SlidingWindow

    now = [start]
    return SlidingWindow(limit=limit, window_seconds=window_seconds, clock=lambda: now[0]), now


class Window(unittest.TestCase):
    def test_nothing_drips_back_halfway_through_the_window(self):
        # A token bucket with the same rate would allow about half the limit here.
        limiter, now = make(10, 10)
        limiter.allow("a", cost=10)
        now[0] = 5.0
        self.assertFalse(limiter.allow("a").allowed)

    def test_no_double_burst_across_a_window_boundary(self):
        # A fixed window would allow a second full burst at 10.1.
        limiter, now = make(10, 10)
        now[0] = 9.0
        limiter.allow("a", cost=10)
        now[0] = 10.1
        self.assertFalse(limiter.allow("a").allowed)


class SharedCases(unittest.TestCase):
    """The same file will be read by the Java version."""

    def load(self):
        self.assertTrue(CASES.is_file(), f"missing {CASES.relative_to(ROOT)}")
        cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
        self.assertTrue(cases, "no cases")
        return cases

    def test_every_case_passes(self):
        for case in self.load():
            with self.subTest(case["name"]):
                self.assertTrue(case["steps"], "a case needs steps")
                limiter, now = make(case["limit"], case["window_seconds"])
                for step in case["steps"]:
                    now[0] = step["at"]
                    result = limiter.allow(step["client"], cost=step.get("cost", 1))
                    self.assertIs(result.allowed, step["allowed"], step)
                    self.assertEqual(result.remaining, step["remaining"], step)
                    if step["retry_after"] is None:
                        self.assertIsNone(result.retry_after, step)
                    else:
                        self.assertIsNotNone(result.retry_after, step)
                        self.assertAlmostEqual(result.retry_after, step["retry_after"], places=6)

    def test_cases_cover_the_general_behaviour(self):
        cases = self.load()
        steps = [s for c in cases for s in c["steps"]]
        pairs = [(a, b) for c in cases for a, b in zip(c["steps"], c["steps"][1:])]
        self.assertTrue(any(len({s["client"] for s in c["steps"]}) > 1 for c in cases), "separate clients")
        self.assertTrue(any(s.get("cost", 1) > 1 and s["allowed"] for s in steps), "cost over 1")
        self.assertTrue(any(s["retry_after"] is None for s in steps), "cost over the limit")
        self.assertTrue(any(not s["allowed"] and s["retry_after"] for s in steps), "burst then refused")
        self.assertTrue(any(b["at"] < a["at"] for a, b in pairs), "clock going backwards")
        self.assertTrue(
            any(
                not a["allowed"] and b["allowed"] and b["at"] > a["at"] and a["client"] == b["client"]
                for a, b in pairs
            ),
            "refused, then allowed later",
        )


class Readme(unittest.TestCase):
    def test_readme_compares_the_two_limiters(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        for needed in ("SlidingWindow", "window_seconds", "TokenBucket", "sliding_window.json"):
            with self.subTest(needed):
                self.assertIn(needed, text)
        for topic in (r"accura", r"memory", r"burst"):
            # Each topic must be discussed where the sliding window is, in one section.
            with self.subTest(topic):
                sections = re.split(r"(?m)^## ", text)
                self.assertTrue(
                    any(
                        all(re.search(t, s, re.I) for t in (topic, "sliding", "bucket", "accura"))
                        for s in sections
                    ),
                    f"no section compares the limiters on {topic!r}",
                )


if __name__ == "__main__":
    unittest.main()
