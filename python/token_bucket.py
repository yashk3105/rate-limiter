"""Token bucket rate limiter for one process, safe to share between threads."""
import math
import threading
from typing import NamedTuple, Optional

from idle_clients import IdleClients

# Tokens of slack for rounding in the token arithmetic. Rounding of the clock is
# handled by rounding retry_after up instead, so it needs no slack.
_EPSILON = 1e-9


class Result(NamedTuple):
    allowed: bool
    remaining: int  # whole tokens left after this call
    retry_after: Optional[float]  # seconds; 0 if allowed, None if it can never be allowed


class TokenBucket:
    """Each client has a bucket of `capacity` tokens that starts full.

    `clock` takes no arguments and returns the time in seconds.
    """

    def __init__(self, capacity, refill_per_second, clock):
        if not all(math.isfinite(v) and v > 0 for v in (capacity, refill_per_second)):
            raise ValueError("capacity and refill_per_second must be finite and above 0")
        self._capacity = capacity
        self._rate = refill_per_second
        self._clock = clock
        # A large bucket rounds more coarsely than _EPSILON.
        self._slack = max(_EPSILON, 4 * math.ulp(capacity))
        self._buckets = {}  # client -> (tokens, latest time seen)
        self._idle = IdleClients(self._buckets, self._latest_if_full)
        self._lock = threading.Lock()

    def allow(self, client, cost=1):
        """Take `cost` tokens from the client's bucket if it holds that many."""
        if not (math.isfinite(cost) and cost > 0):
            raise ValueError("cost must be finite and above 0")
        with self._lock:
            return self._allow(client, cost)

    def client_count(self):
        """Number of clients whose state is being kept."""
        with self._lock:
            return len(self._buckets)

    def _allow(self, client, cost):
        now = self._clock()
        if not math.isfinite(now):
            raise ValueError("clock must return a finite time")
        self._idle.sweep(now)
        bucket = self._buckets.get(client)
        if bucket is None:
            bucket = (self._capacity, max(now, self._idle.not_before))
            self._idle.add(client)
        tokens, latest = bucket
        # A clock that goes backwards adds nothing, and `latest` stays where it
        # was so the same time is not refilled twice.
        tokens = self._refilled(tokens, latest, now)
        latest = max(latest, now)

        if cost > self._capacity:
            allowed, retry_after = False, None
        elif tokens + self._slack >= cost:
            allowed, retry_after = True, 0
            # May end a hair below 0. Keeping that debt stops slack adding up.
            tokens -= cost
        else:
            allowed, retry_after = False, self._wait(tokens, cost, latest)

        self._buckets[client] = (tokens, latest)
        return Result(allowed, max(0, math.floor(tokens + self._slack)), retry_after)

    def _refilled(self, tokens, latest, now):
        return min(self._capacity, tokens + max(0, now - latest) * self._rate)

    def _latest_if_full(self, bucket, now):
        """A full bucket answers the same as a new one, so it can be forgotten."""
        tokens, latest = bucket
        return latest if self._refilled(tokens, latest, now) >= self._capacity else None

    def _wait(self, tokens, cost, latest):
        """Seconds after `latest` at which the clock will show enough refill."""
        wait = (cost - tokens) / self._rate
        ready = latest + wait
        if not math.isfinite(ready):
            return wait
        # A large clock value can only hold certain times (at Unix time they are
        # about 0.24 microseconds apart), so `ready` may have been rounded to
        # just too early. Move it later until it is enough.
        step = math.ulp(ready)
        while tokens + (ready - latest) * self._rate + self._slack < cost:
            ready += step
            step *= 2
        return max(wait, ready - latest)
