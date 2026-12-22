"""Forgets idle clients a few at a time, so no call has to scan all of them."""
from collections import deque

# Clients looked at per call. A call adds at most one, so 2 or more keeps up.
_CHECKS = 2


class IdleClients:
    """Removes idle entries from a limiter's dict of client states.

    `latest_if_idle(state, now)` returns None while the state still matters, and
    otherwise the latest time that client was seen. Not thread safe: call it
    while holding the limiter's lock.
    """

    def __init__(self, states, latest_if_idle):
        self._states = states
        self._latest_if_idle = latest_if_idle
        self._queue = deque()  # every client in `states`, next to check first
        # A new client's time starts no earlier than this, so a clock that goes
        # backwards cannot replay time that a forgotten client had already used.
        self.not_before = float("-inf")

    def add(self, client):
        """Call once for each client put into `states`."""
        self._queue.append(client)

    def sweep(self, now):
        for _ in range(min(_CHECKS, len(self._queue))):
            client = self._queue.popleft()
            latest = self._latest_if_idle(self._states[client], now)
            if latest is None:
                self._queue.append(client)
            else:
                del self._states[client]
                self.not_before = max(self.not_before, now, latest)
