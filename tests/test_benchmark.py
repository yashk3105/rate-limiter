"""Acceptance tests for T-006: the benchmark (Python only until Java exists)."""
import platform
import re
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ITERATIONS = 500  # small, to keep the test quick


class Benchmark(unittest.TestCase):
    def test_prints_measured_results_with_machine_and_settings(self):
        started = time.perf_counter()
        run = subprocess.run(
            [sys.executable, str(ROOT / "python" / "benchmark.py"), "--iterations", str(ITERATIONS)],
            cwd=ROOT, capture_output=True, text=True, timeout=60)
        elapsed = time.perf_counter() - started
        self.assertEqual(run.returncode, 0, run.stderr)
        out = run.stdout

        # The machine it ran on, and the settings.
        self.assertIn(platform.machine(), out)
        self.assertIn(platform.python_version(), out)
        self.assertRegex(out, rf"(?m)^iterations: {ITERATIONS}\b")

        # One result line for each in-process limiter.
        for name in ("token_bucket", "sliding_window"):
            found = re.search(rf"(?m)^{name}: ([\d,]+(?:\.\d+)?) calls/s\b", out)
            self.assertIsNotNone(found, f"no '{name}: N calls/s' line in:\n{out}")
            # The timed calls happened inside this process run, so a measured
            # rate cannot be lower than all of them spread over the whole run.
            self.assertGreaterEqual(float(found[1].replace(",", "")), ITERATIONS / elapsed)

        # Java does not exist yet, so there can be no number for it.
        self.assertNotRegex(out, r"(?im)^.*java.*\d[\d,.]* calls/s")


if __name__ == "__main__":
    unittest.main()
