"""Sliding window rate limiter for one process, safe to share between threads.

It keeps a log of what each client was allowed, so the count is not an estimate.
"""
import math
import threading
from collections import deque
from fractions import Fraction

from idle_clients import IdleClients
from token_bucket import Result

# Slack for costs that have no exact binary value, such as ten costs of 0.1.
_EPSILON = 1e-9


class _Log:
    def __init__(self, now):
        self.entries = deque()  # (time, cost) of allowed calls, oldest first
        self.used = Fraction(0)  # exact sum of the costs, so it never drifts
        self.latest = now  # latest time seen


class SlidingWindow:
    """Each client may take up to `limit` in any `window_seconds`.

    `clock` takes no arguments and returns the time in seconds.
    """

    def __init__(self, limit, window_seconds, clock):
        if not all(math.isfinite(v) and v > 0 for v in (limit, window_seconds)):
            raise ValueError("limit and window_seconds must be finite and above 0")
        self._limit = limit
        self._window = window_seconds
        self._clock = clock
        slack = max(_EPSILON, 4 * math.ulp(limit))
        self._ceiling = Fraction(limit) + Fraction(slack)
        self._logs = {}  # client -> _Log
        self._idle = IdleClients(self._logs, self._latest_if_expired)
        self._lock = threading.Lock()

    def allow(self, client, cost=1):
        """Count `cost` against the client if the window has room for it."""
        if not (math.isfinite(cost) and cost > 0):
            raise ValueError("cost must be finite and above 0")
        with self._lock:
            return self._allow(client, cost)

    def client_count(self):
        """Number of clients whose state is being kept."""
        with self._lock:
            return len(self._logs)

    def _allow(self, client, cost):
        now = self._clock()
        if not math.isfinite(now):
            raise ValueError("clock must return a finite time")
        self._idle.sweep(now)
        log = self._logs.get(client)
        if log is None:
            log = self._logs[client] = _Log(max(now, self._idle.not_before))
            self._idle.add(client)
        # A clock that goes backwards frees nothing: `latest` stays where it was.
        log.latest = max(log.latest, now)
        entries = log.entries
        while entries and log.latest - entries[0][0] >= self._window:
            log.used -= entries.popleft()[1]

        amount = Fraction(cost)
        if cost > self._limit:
            allowed, retry_after = False, None
        elif log.used + amount <= self._ceiling:
            allowed, retry_after = True, 0
            log.used += amount
            # Calls at the same time expire together, so they share an entry.
            if entries and entries[-1][0] == log.latest:
                entries[-1] = (log.latest, entries[-1][1] + amount)
            else:
                entries.append((log.latest, amount))
        else:
            allowed, retry_after = False, self._wait(log, amount)

        return Result(allowed, max(0, math.floor(self._ceiling - log.used)), retry_after)

    def _latest_if_expired(self, log, now):
        """A log with nothing left to count can be forgotten."""
        if log.entries and now - log.entries[-1][0] < self._window:
            return None
        return log.latest

    def _wait(self, log, amount):
        """Seconds after `latest` at which enough of the log will have expired."""
        excess = log.used + amount - self._ceiling
        for time, cost in log.entries:
            excess -= cost
            if excess <= 0:
                break
        # Both sums below can round to just too early, so move them later until
        # they pass the same test that expires an entry.
        ready = time + self._window
        step = math.ulp(ready)
        while ready - time < self._window:
            ready += step
            step *= 2
        wait = ready - log.latest
        step = math.ulp(wait)
        while log.latest + wait < ready:
            wait += step
            step *= 2
        return wait
