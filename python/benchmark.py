"""Times `allow` on the in-process limiters and prints what was measured.

    python python/benchmark.py [--iterations N]
"""
import argparse
import os
import platform
import time

from sliding_window import SlidingWindow
from token_bucket import TokenBucket

CLIENTS = 100
WINDOW_SECONDS = 60


def measure(limiter, iterations):
    """Calls per second and how many were allowed, for one thread."""
    names = [f"client-{i}" for i in range(CLIENTS)]
    allow = limiter.allow
    allowed = 0
    started = time.perf_counter()
    for i in range(iterations):
        allowed += allow(names[i % CLIENTS]).allowed
    elapsed = time.perf_counter() - started
    return iterations / elapsed, allowed


def positive_int(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def main():
    parser = argparse.ArgumentParser(description="Benchmark the in-process limiters.")
    parser.add_argument("--iterations", type=positive_int, default=200_000,
                        help="calls to time for each limiter (default: %(default)s)")
    iterations = parser.parse_args().iterations
    # Room for every call, so what is timed is the allowed path.
    limit = iterations

    print(f"machine: {platform.machine()}, {os.cpu_count()} CPUs")
    print(f"system: {platform.system()} {platform.release()}")
    print(f"python: {platform.python_implementation()} {platform.python_version()}")
    print(f"iterations: {iterations} calls for each limiter, one run each")
    print(f"settings: 1 thread, {CLIENTS} clients in turn, cost 1, clock time.monotonic")
    print(f"token_bucket settings: capacity={limit}, refill_per_second={limit / WINDOW_SECONDS:g}")
    print(f"sliding_window settings: limit={limit}, window_seconds={WINDOW_SECONDS}")

    limiters = (
        ("token_bucket", TokenBucket(limit, limit / WINDOW_SECONDS, time.monotonic)),
        ("sliding_window", SlidingWindow(limit, WINDOW_SECONDS, time.monotonic)),
    )
    for name, limiter in limiters:
        rate, allowed = measure(limiter, iterations)
        print(f"{name}: {rate:,.0f} calls/s ({allowed} of {iterations} allowed)")


if __name__ == "__main__":
    main()
