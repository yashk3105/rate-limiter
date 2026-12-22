"""T-005: the same random calls get the same answers from Java and from Python.

Skipped where there is no JDK.
"""
import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "python"))

from sliding_window import SlidingWindow
from token_bucket import TokenBucket

# Input lines: "N b|w first second" builds a limiter, "C at client cost" calls it.
DRIVER = """
import java.io.BufferedReader;
import java.io.InputStreamReader;

public class Driver {
    public static void main(String[] args) throws Exception {
        BufferedReader in = new BufferedReader(new InputStreamReader(System.in));
        double[] now = {0};
        Limiter limiter = null;
        StringBuilder out = new StringBuilder();
        for (String line; (line = in.readLine()) != null; ) {
            String[] p = line.split(" ");
            if (p[0].equals("N")) {
                double a = Double.parseDouble(p[2]), b = Double.parseDouble(p[3]);
                limiter = p[1].equals("b") ? new TokenBucket(a, b, () -> now[0])
                    : new SlidingWindow(a, b, () -> now[0]);
            } else {
                now[0] = Double.parseDouble(p[1]);
                Result r = limiter.allow(p[2], Double.parseDouble(p[3]));
                out.append(r.allowed() ? 1 : 0).append(' ').append(r.remaining()).append(' ')
                    .append(r.retryAfter()).append(' ').append(limiter.clientCount()).append('\\n');
            }
        }
        System.out.print(out);
    }
}
"""


def has_jdk():
    if not shutil.which("javac") or not shutil.which("java"):
        return False
    return subprocess.run(["javac", "-version"], capture_output=True).returncode == 0


def random_calls(trials=2000, seed=5):
    """Returns the driver's input and what Python answered to each call."""
    rng = random.Random(seed)
    lines, expected = [], []
    for _ in range(trials):
        kind = rng.choice("bw")
        first = rng.choice([1, 5, 100, 0.3, 2.5, 1e6, 1e17, 1e30])
        second = rng.choice([1e-9, 0.01, 1, 10 / 3, 60])
        now = [rng.choice([0.0, -50.0, 1e6, 1.8e9])]
        limiter = (TokenBucket if kind == "b" else SlidingWindow)(first, second, lambda: now[0])
        lines.append(f"N {kind} {float(first)!r} {float(second)!r}")
        period = second if kind == "w" else min(first / second, 1e12)
        clients = rng.choice([1, 3, 40])
        for _ in range(rng.randint(1, 120)):
            now[0] += rng.choice(
                [0, 0, rng.random() * period / 4, period, 3 * period, -period / 2])
            client = f"c{rng.randrange(clients)}"
            cost = float(rng.choice(
                [1, 1, 0.1, 0.3, first, first / 3, first * 2, rng.random() * first + 1e-12]))
            result = limiter.allow(client, cost)
            lines.append(f"C {now[0]!r} {client} {cost!r}")
            retry = None if result.retry_after is None else float(result.retry_after)
            expected.append((result.allowed, min(result.remaining, 2**63 - 1), retry,
                             limiter.client_count()))
    return "\n".join(lines) + "\n", expected


@unittest.skipUnless(has_jdk(), "needs a JDK")
class JavaMatchesPython(unittest.TestCase):
    def test_random_calls_give_identical_answers(self):
        calls, expected = random_calls()
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "Driver.java")
            source.write_text(DRIVER)
            built = subprocess.run(
                ["javac", "-d", folder, "-sourcepath", str(ROOT / "java"), str(source)],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(built.returncode, 0, built.stderr)
            run = subprocess.run(["java", "-cp", folder, "Driver"], input=calls,
                                 capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr)

        got = []
        for line in run.stdout.splitlines():
            allowed, remaining, retry, count = line.split()
            got.append((allowed == "1", int(remaining),
                        None if retry == "null" else float(retry), int(count)))
        self.assertEqual(len(got), len(expected))
        differ = [(i, e, g) for i, (e, g) in enumerate(zip(expected, got)) if e != g]
        self.assertEqual(differ[:5], [], f"{len(differ)} of {len(got)} calls differ")
        # The calls must include refusals of both kinds, or they compare too little.
        self.assertTrue(any(not e[0] and e[2] is None for e in expected))
        self.assertTrue(any(not e[0] and e[2] is not None for e in expected))


if __name__ == "__main__":
    unittest.main()
