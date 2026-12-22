"""Acceptance tests for T-003: safe under many threads, idle clients forgotten.

The interface under test, for both limiters:
    the same constructors and allow() as before, with no new settings
    client_count() -> number of clients whose state is being kept

A client is idle once forgetting it cannot change any answer: its bucket is full
again, or none of its logged calls still counts. Idle clients are removed during
later calls to allow(), by the injected clock. There is no background thread.
"""
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))

THREADS = 16
# Real time, used only to make threads overlap. No limiter sees it (they read the
# injected clock), and safe code gives the same answers however long it is.
PAUSE = 0.001


class Key:
    """A client name that makes threads change over while it is being looked up.

    Each thread's first lookup waits for the other threads' first lookups, so
    unprotected code has them all read the same state. Where a lock stops them
    arriving together, the wait gives up and they carry on.
    """

    def __init__(self, threads):
        self._together = threading.Barrier(threads, timeout=0.2)
        self._seen = threading.local()

    def __hash__(self):
        if not getattr(self._seen, "waited", False):
            self._seen.waited = True
            try:
                self._together.wait()
            except threading.BrokenBarrierError:
                pass
        time.sleep(PAUSE)  # lets other threads in between a read and its write
        return 1


def run_threads(test, work, threads=THREADS):
    """Run work(index) in several threads and fail on any error or hang."""
    errors = []

    def guarded(index):
        try:
            work(index)
        except BaseException as error:
            errors.append(error)

    running = [threading.Thread(target=guarded, args=(i,), daemon=True) for i in range(threads)]
    for thread in running:
        thread.start()
    for thread in running:
        thread.join(timeout=60)
    test.assertFalse(any(t.is_alive() for t in running), "a thread did not finish")
    test.assertEqual(errors, [])


class Contract:
    """Mixed into one TestCase per limiter. Every limiter here has a limit of 5,
    and a client that used all of it is idle 10 seconds later."""

    def build(self, clock):
        raise NotImplementedError

    def make(self):
        now = [0.0]
        return self.build(lambda: now[0]), now

    def setUp(self):
        interval = sys.getswitchinterval()
        self.addCleanup(sys.setswitchinterval, interval)
        sys.setswitchinterval(1e-6)

    # Many threads

    def test_many_threads_on_one_client_never_pass_the_limit(self):
        limiter, _ = self.make()
        key = Key(THREADS)
        allowed = []

        def work(_):
            for _ in range(20):
                if limiter.allow(key).allowed:
                    allowed.append(1)

        run_threads(self, work)
        self.assertEqual(len(allowed), 5)

    def test_many_threads_stay_within_the_limit_while_idle_clients_are_removed(self):
        limiter, now = self.make()
        a, b = Key(8), Key(8)
        for turn in range(10):
            now[0] = turn * 10.0  # everyone from the turn before is now idle
            allowed = {a: [], b: []}

            def work(index):
                for i in range(10):
                    limiter.allow((turn, index, i))  # a new client every time
                    for name in allowed:
                        if limiter.allow(name).allowed:
                            allowed[name].append(1)

            run_threads(self, work, threads=8)
            self.assertEqual([len(v) for v in allowed.values()], [5, 5], f"turn {turn}")

    # Idle clients

    def test_client_count_counts_each_client_once(self):
        limiter, _ = self.make()
        self.assertEqual(limiter.client_count(), 0)
        for name in ("a", "b", "a", "c", "a"):
            limiter.allow(name)
        self.assertEqual(limiter.client_count(), 3)

    def test_memory_stays_bounded_as_clients_come_and_go(self):
        limiter, now = self.make()
        for turn in range(200):
            now[0] = turn * 10.0
            for i in range(100):
                limiter.allow((turn, i))
            self.assertGreaterEqual(limiter.client_count(), 100, "removed a client still in use")
            self.assertLessEqual(limiter.client_count(), 300, f"after {(turn + 1) * 100} clients")

    def test_clients_only_ever_refused_do_not_pile_up(self):
        limiter, now = self.make()
        for turn in range(200):
            now[0] = turn * 10.0
            for i in range(100):
                self.assertFalse(limiter.allow((turn, i), cost=6).allowed)
            self.assertLessEqual(limiter.client_count(), 300)

    def test_idle_clients_are_forgotten_when_others_keep_calling(self):
        limiter, now = self.make()
        for i in range(500):
            limiter.allow(i, cost=5)
        self.assertEqual(limiter.client_count(), 500)
        now[0] = 1000.0
        for _ in range(2000):
            limiter.allow("still here")
        self.assertLessEqual(limiter.client_count(), 10)
        self.assertTrue(limiter.allow(0, cost=5).allowed, "a returning client starts afresh")

    def test_a_client_that_is_not_yet_idle_is_kept(self):
        limiter, now = self.make()
        limiter.allow("a", cost=5)
        now[0] = 8.0
        for i in range(2000):
            limiter.allow(i)
        # At 8 seconds neither limiter has given the whole limit back.
        self.assertFalse(limiter.allow("a", cost=5).allowed)


class TokenBucketThreadsAndIdle(Contract, unittest.TestCase):
    def build(self, clock):
        from token_bucket import TokenBucket

        return TokenBucket(capacity=5, refill_per_second=0.5, clock=clock)


class SlidingWindowThreadsAndIdle(Contract, unittest.TestCase):
    def build(self, clock):
        from sliding_window import SlidingWindow

        return SlidingWindow(limit=5, window_seconds=10, clock=clock)


if __name__ == "__main__":
    unittest.main()
