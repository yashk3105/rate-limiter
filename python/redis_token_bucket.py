"""Token bucket shared by several servers through Redis.

Each call runs one Lua script, which Redis runs atomically. This is the only
module that needs the `redis` package (requirements/redis.txt).
"""
import logging
import math

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

from token_bucket import Result, TokenBucket

_log = logging.getLogger(__name__)

# Seconds a caller is told to wait when Redis is down and the call is refused.
_DOWN_RETRY_AFTER = 1.0

# The refill and allow rules are those of TokenBucket._allow. Floats are stored
# and returned as '%.17g' strings: Redis truncates Lua numbers to integers, and
# 17 digits are needed to read back the same double.
_SCRIPT = """
local capacity = tonumber(ARGV[1])
local rate = tonumber(ARGV[2])
local cost = tonumber(ARGV[3])
local slack = tonumber(ARGV[4])
local now = tonumber(ARGV[5])
if not now then
  local time = redis.call('TIME')
  now = tonumber(time[1]) + tonumber(time[2]) / 1000000
end

local state = redis.call('HMGET', KEYS[1], 'tokens', 'latest')
local tokens = tonumber(state[1])
local latest = tonumber(state[2])
if not tokens then
  tokens, latest = capacity, now
end
tokens = math.min(capacity, tokens + math.max(0, now - latest) * rate)
latest = math.max(latest, now)

local allowed = 0
if cost <= capacity and tokens + slack >= cost then
  allowed = 1
  tokens = tokens - cost
end

local stored_tokens = string.format('%.17g', tokens)
local stored_latest = string.format('%.17g', latest)
redis.call('HSET', KEYS[1], 'tokens', stored_tokens, 'latest', stored_latest)
-- A missing key is a full bucket, so the key can expire once it would be full.
local full_in = (capacity - tokens) / rate + latest - now
local ttl = math.min(1e12, math.ceil(full_in * 1000) + 1000)
redis.call('PEXPIRE', KEYS[1], string.format('%.0f', ttl))
return {allowed, stored_tokens, stored_latest}
"""


def connect(url, timeout=0.2):
    """A Redis client for the limiter: short timeouts and no retries.

    A retry after a lost reply could take the tokens twice.
    """
    return redis.Redis.from_url(
        url,
        socket_timeout=timeout,
        socket_connect_timeout=timeout,
        retry=Retry(NoBackoff(), 0),
        retry_on_timeout=False,
    )


class RedisTokenBucket:
    """TokenBucket with its buckets kept in Redis, so servers share them.

    `client` is a Redis client, such as one from `connect`. Without a `clock`
    the Redis server's time is used. `fail_open` says whether calls are allowed
    while Redis cannot be reached.
    """

    def __init__(self, client, capacity, refill_per_second, clock=None,
                 prefix="ratelimit", fail_open=False):
        # Never calls its `allow`: it checks the settings and works out waits.
        self._bucket = TokenBucket(capacity, refill_per_second, clock)
        self._capacity = float(capacity)
        self._rate = float(refill_per_second)
        self._clock = clock
        self._prefix = prefix
        self._fail_open = fail_open
        self._script = client.register_script(_SCRIPT)

    def allow(self, client, cost=1):
        """Take `cost` tokens from the client's bucket if it holds that many."""
        if not isinstance(client, str):
            raise TypeError("client must be a str")
        if not (math.isfinite(cost) and cost > 0):
            raise ValueError("cost must be finite and above 0")
        cost = float(cost)
        now = ""  # the script reads the server's time
        if self._clock is not None:
            now = self._clock()
            if not math.isfinite(now):
                raise ValueError("clock must return a finite time")
            now = float(now)

        slack = self._bucket._slack
        try:
            allowed, tokens, latest = self._script(
                keys=[f"{self._prefix}:{client}"],
                args=[self._capacity, self._rate, cost, slack, now],
            )
        except (redis.exceptions.AuthenticationError, redis.exceptions.AuthorizationError):
            raise  # subclasses of ConnectionError, but bad setup must not fail open
        except (redis.exceptions.ConnectionError, redis.exceptions.TimeoutError) as error:
            return self._down(error)

        tokens = float(tokens)
        if allowed:
            retry_after = 0
        elif cost > self._capacity:
            retry_after = None
        else:
            retry_after = self._bucket._wait(tokens, cost, float(latest))
        return Result(bool(allowed), max(0, math.floor(tokens + slack)), retry_after)

    def _down(self, error):
        _log.warning("Redis unreachable, call %s: %s",
                     "allowed" if self._fail_open else "refused", error)
        if self._fail_open:
            return Result(True, 0, 0)
        return Result(False, 0, _DOWN_RETRY_AFTER)
