<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="./images/hero-phone.svg">
    <img alt="Rate limiter. The same requests and the same limit of 10 in 10 seconds give two different answers: the token bucket lets 19 through in one 10-second span, the sliding window never more than 10." src="./images/hero.svg" width="840">
  </picture>
</p>

<p align="center">
  <a href="https://yashk3105.github.io/rate-limiter/"><strong>Try it live</strong></a>
  &nbsp;·&nbsp;
  <a href="#the-problem-it-solves">The problem it solves</a>
  &nbsp;·&nbsp;
  <a href="#run-it">Run it</a>
  &nbsp;·&nbsp;
  <a href="#which-one-to-use">Which one to use</a>
  &nbsp;·&nbsp;
  <a href="#the-details">The details</a>
</p>

A rate limiter decides whether a request may go through under a limit such as 100 a minute, and says when to try again. This one is built twice, in **Python and Java**, and both give the same answers.

The picture is a real run of the code in this repository. Both limiters had a limit of 10 requests in 10 seconds and got the same 43 requests. The bucket starts full and refills while it is used, so **19** got through in one 10-second span. The window counts what really happened, so it never let more than **10** through. [Send your own requests](https://yashk3105.github.io/rate-limiter/) and watch it happen.

**This is my personal project.** It isn't connected to, sponsored by or endorsed by any employer, past or present. It was built by my [AI Team](https://github.com/yashk3105/ai-team): I set the requirements, made the design decisions and reviewed the results.

## The problem it solves

Any service that others can call has the same weak spot: one client can take more than its share. It may be an attack. More often it's a script with a bug, or an app that retries too eagerly.

| What goes wrong | What it costs a business | What a limit does |
|---|---|---|
| One client floods the service | Everyone else gets slow pages or errors | That client is told to wait. The others don't notice |
| Calls run up a bill, such as an AI model or text messages | A surprise invoice | Spending per customer has a ceiling |
| Someone guesses passwords or copies the whole catalogue | Stolen accounts, lost data | Thousands of tries become a few |
| A customer uses more than their plan | Paid tiers mean little | Each plan gets the limit it pays for |
| Refused apps retry at once | A small outage becomes a big one | Each refusal says exactly when to come back |

**Why two versions:** the right one is a business choice. If short bursts are fine, the token bucket feels better to customers. If a limit is a promise, like a paid quota, the sliding window holds it. This is a library with a demo. No company runs it, so I have no production results to show.

## What happens to a request

<p align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="./images/request-phone.svg">
    <img alt="A request asks the limiter if there is room under the limit. Yes: 200, and how many are left. No: 429, and when to try again. Counts live in memory for one server, or in Redis for several." src="./images/request.svg" width="840">
  </picture>
</p>

| | |
|---|---|
| **Built with** | Python 3.9+, Java 21, Redis with a Lua script, FastAPI |
| **Tests** | 114 in Python (113 pass, 1 needs a real Redis server and is skipped), plus a Java suite with no failures |
| **Same answers in both languages** | 13 shared cases, and random calls compared between Python and Java |
| **Not done yet** | A run against a real Redis server, and a speed test in Java. More in "What can fail", under [The details](#the-details) |

## Which one to use

| | Token bucket | Sliding window |
| --- | --- | --- |
| **Choose it when** | Memory matters, or you want a steady flow | The limit must hold in every span of time |
| **Lets through** | Nearly twice the limit in one window, at worst | Never more than the limit, apart from a tiny rounding slack |
| **After a burst** | Comes back a little at a time | Comes back when the old requests expire |
| **Remembers** | Two numbers per client | Every allowed request in the window |
| **Several servers** | Yes, through Redis (Python) | Not built |

<details>
<summary>The full comparison</summary>

Compared for the same `limit` per `window_seconds`, so a bucket with `capacity=limit` and `refill_per_second=limit / window_seconds`. This compares how they work, not measurements: the [benchmark](#benchmark) times speed only, and memory use has not been measured.

| | Sliding window (log) | Token bucket |
| --- | --- | --- |
| Accuracy | Counts the actual calls: never more than `limit` in any span of `window_seconds`, apart from the rounding slack below. | Enforces an average rate. A full bucket emptied at once, plus what refills, can let through nearly `2 * limit` in one window. |
| Memory per client | Grows with use: one entry for each distinct time in the window with an allowed call. With costs of 1 that is at most `limit` entries; smaller costs allow more. | Fixed: two numbers, whatever the limit. |
| Bursts | Up to `limit` at once. Capacity comes back only when those calls expire, all together if they were made together. | Up to `capacity` at once. Capacity then comes back steadily. |

A call does a fixed amount of work in the bucket. In the window it also removes expired entries, and a refused call reads entries from the oldest until enough would be free. Choose the window when the limit must hold in every span of time, and the bucket when memory matters or steady refilling is wanted.

</details>

## Run it

The library needs Python 3.9 or later and nothing else. Save this as `example.py` in the repository root and run `python3 example.py`:

```python
import sys
import time

sys.path.insert(0, "python")
from token_bucket import TokenBucket

# 100 requests a minute, with bursts of up to 100.
limiter = TokenBucket(capacity=100, refill_per_second=100 / 60, clock=time.monotonic)

result = limiter.allow("client-1")          # cost defaults to 1
print(result.allowed, result.remaining, result.retry_after)   # True 99 0
```

<details>
<summary>Setting up an environment, for the optional parts and the tests</summary>

Redis and FastAPI are optional: only the shared limiter needs a Redis package and server, and only the web demo needs FastAPI.

All commands here are for a macOS or Linux shell, run from the repository root. Set up a virtual environment once, so that `python` and `pip` work below, and activate it again in each new terminal:

```sh
python3 -m venv ~/.venvs/rate-limiter
. ~/.venvs/rate-limiter/bin/activate
```

The environment is kept outside the repository on purpose: on a drive that is not Mac-formatted, macOS adds `._` files that can stop an environment from starting.

</details>

<details>
<summary>What <code>allow</code> returns, and the edge cases</summary>

Each client has its own bucket of `capacity` tokens. It starts full and refills continuously at `refill_per_second`, never past `capacity`. `clock` is any function that returns the time in seconds.

`allow(client, cost=1)` returns:

| Field | Meaning |
| --- | --- |
| `allowed` | `True` if the tokens were taken. A refused call takes none. |
| `remaining` | Whole tokens left after this call, rounded down. |
| `retry_after` | `0` if allowed. If refused, the seconds until the bucket holds `cost` tokens. `None` if it never will. |

- **Cost larger than the bucket:** if `cost` is more than `capacity`, the call is refused without an error, `retry_after` is `None`, and no tokens are taken. Do not retry it.
- **Clock going backwards:** no tokens are added or removed, and refilling resumes only once the clock passes the latest time already seen for that client. `retry_after` does not include that gap.
- **Invalid values:** `capacity`, `refill_per_second` and `cost` must be finite numbers above 0. NaN, infinity, zero and negative values raise `ValueError`, for the first two when the limiter is built. A refused value takes no tokens. `allow` also raises `ValueError` if the clock returns NaN or infinity, and the client's bucket is left as it was.
- **Threads:** one limiter can be shared by many threads. A single lock covers each call, including reading the clock, so calls on one limiter run one at a time. `clock` must not call the limiter.
- **Idle clients:** a client is forgotten once its bucket is full again. See [Idle clients](#idle-clients).

</details>

<details>
<summary>The same in Java</summary>

The Java version is in `java/` and needs JDK 21 and nothing else. It has no Java packages. From the repository root, save this as `Example.java`:

```java
public class Example {
    public static void main(String[] args) {
        // 100 requests a minute, with bursts of up to 100.
        Limiter limiter = new TokenBucket(100, 100.0 / 60, () -> System.nanoTime() / 1e9);

        Result result = limiter.allow("client-1");  // cost defaults to 1
        System.out.println(result.allowed() + " " + result.remaining() + " " + result.retryAfter());  // true 99 0.0
    }
}
```

Then compile it with the library and run it:

```sh
javac -d java/out -sourcepath java Example.java
java -cp java/out Example
```

`SlidingWindow` is built the same way, as `new SlidingWindow(100, 60, clock)`. Both are a `Limiter` and answer as the Python ones do, with these differences in Java:

- `allow` returns a `Result` with `allowed()`, `remaining()` and `retryAfter()`. `retryAfter()` is a `Double`: `0.0` if allowed, and `null` if the call can never be allowed, so check for `null` before using it as a number.
- `remaining()` is a `long` and stops at `Long.MAX_VALUE`.
- Invalid settings, an invalid cost and a clock returning NaN or infinity throw `IllegalArgumentException`.
- A `null` client throws `NullPointerException` and takes nothing. Python accepts `None` as a client.
- Clients are told apart by `equals` and `hashCode`, so do not change a client object while the limiter holds it.
- `clientCount()` returns how many clients are kept.

</details>

## Benchmark

One saved run in Python: **552,359** calls a second for the token bucket and **222,575** for the sliding window, on one thread, allowed calls only.

<details>
<summary>The machine, the settings and what this does not show</summary>

```sh
python python/benchmark.py                        # 200000 calls for each limiter
python python/benchmark.py --iterations 1000000
```

It needs no packages. For the token bucket and the sliding window it times `allow` calls from one thread, spread over 100 clients, and prints the calls per second together with the machine, the Python version and the settings. The limits are set so that every call is allowed, so refused calls are not measured, and the time includes the loop around the calls. Each limiter is timed once, so expect results to differ between runs.

It covers Python only: the Java version is not benchmarked, so this project says nothing about its speed. The Redis limiter and the web demo are not benchmarked.

### A saved run

[`benchmarks/python-2026-12-22.txt`](benchmarks/python-2026-12-22.txt) is the unedited output of `python python/benchmark.py`:

- **Machine:** arm64, 8 CPUs, Darwin 27.2.0, CPython 3.11.2. It ran inside a sandbox on that machine.
- **Settings:** 200000 calls for each limiter, one run each, 1 thread, 100 clients in turn, cost 1, clock `time.monotonic`. Token bucket `capacity=200000`, `refill_per_second=3333.33`; sliding window `limit=200000`, `window_seconds=60`.

| Limiter (Python) | Calls per second | Allowed |
| --- | --- | --- |
| `token_bucket` | 552,359 | 200000 of 200000 |
| `sliding_window` | 222,575 | 200000 of 200000 |

This is a single run of allowed calls only. It says nothing about refused calls, many threads, memory use or other machines.

</details>

## The details

Everything else is here. Open what you need.

<details>
<summary><strong>Sliding window</strong>: how to use it, and what it remembers</summary>

### Sliding window

`SlidingWindow` (in `python/sliding_window.py`) has the same `allow(client, cost=1)` and the same three result fields as `TokenBucket`, so one can replace the other:

```python
from sliding_window import SlidingWindow

# At most 100 requests in any 60 seconds.
limiter = SlidingWindow(limit=100, window_seconds=60, clock=time.monotonic)
```

It logs the time and cost of every allowed call, and a call stops counting `window_seconds` after it was made. `remaining` is how much of the limit is free now, rounded down. `retry_after` is the seconds until enough logged calls have expired for `cost` to fit.

Cost over the limit, a clock going backwards, invalid values (`limit` and `window_seconds` must be finite and above 0) and thread safety are as described for the token bucket above: while the clock is behind, nothing expires. A client is forgotten once none of its logged calls still counts.

</details>

<details>
<summary><strong>Shared limit through Redis</strong>: one limit for several servers, and what happens when Redis is down</summary>

### Shared limit through Redis

`RedisTokenBucket` (in `python/redis_token_bucket.py`) is a token bucket whose buckets are kept in Redis, so all servers using the same Redis share one limit per client. It needs Redis 5 or later and the `redis` package:

```sh
pip install -r requirements-redis.txt
```

```python
import sys

sys.path.insert(0, "python")
from redis_token_bucket import RedisTokenBucket, connect

limiter = RedisTokenBucket(connect("redis://localhost:6379/0"),
                           capacity=100, refill_per_second=100 / 60)
result = limiter.allow("client-1")
```

`allow(client, cost=1)` returns the same three fields as `TokenBucket`, and `client` must be a `str`. Each call is one Lua script, so Redis checks and updates the bucket atomically. Time comes from the Redis server, one clock for all servers; `clock=` replaces it, mainly for tests. The key is `ratelimit:<client>` (change the first part with `prefix=`) and expires about a second after the bucket would be full again.

### When Redis is down

The limiter treats Redis as down when redis-py reports a connection error or a timeout, other than a refused login or permission. That covers:

- Redis cannot be reached, or does not answer in time.
- Redis replies that it is still loading its data (`LOADING`), that it has reached its limit of clients (`ERR max number of clients reached`), or that there is a problem with its LDAP login service (`ERR problem with LDAP service`).
- Your client's own connection pool has no connection to give.

Then a warning is logged, nothing is raised, and:

| Setting | Result (`allowed`, `remaining`, `retry_after`) | Effect |
| --- | --- | --- |
| `fail_open=False` (default) | `False, 0, 1.0` | The limit holds, but an outage of Redis refuses every limited request. |
| `fail_open=True` | `True, 0, 0` | Requests keep flowing, with no limit until Redis is back. |

To opt in to allowing calls, pass `fail_open=True` when building the limiter. A wrong password, a missing permission and every other error reply (such as `OOM` or `READONLY`) are raised to the caller with either setting.

`connect(url, timeout=0.2)` sets the connect and read timeouts to `timeout` seconds and never retries.

### Limits

- A call that timed out may already have been charged. A failover can lose recent counts, so briefly more than the limit can get through.
- If you pass in your own Redis client, give it short timeouts and no retries: a retry after a lost reply can charge twice.
- Limiters that share a `prefix` must use the same `capacity` and `refill_per_second`.
- Key expiry runs on the Redis machine's real clock, even with `clock=`. There is no guard, as under [Idle clients](#idle-clients), against a clock that goes backwards after a key has expired.
- If Redis evicts a key to free memory, that client starts with a full bucket again.
- There is no `client_count()`, and no sliding window through Redis.

</details>

<details>
<summary><strong>Web demo</strong>: a small FastAPI app that answers 429 with a <code>Retry-After</code> header</summary>

### Web demo

`python/web_demo.py` is a FastAPI app with one endpoint, `GET /limited`, limited per client address by a token bucket: bursts of 5, then 1 request a second. From the repository root:

```sh
pip install -r requirements-web.txt
python -m uvicorn --app-dir python web_demo:app --no-proxy-headers
```

Then, in another terminal, run this more than 5 times in quick succession:

```sh
curl -i http://127.0.0.1:8000/limited
```

An allowed request gets `200` and `{"allowed":true,"remaining":4}` (the number counts down). A refused one gets `429`, `{"allowed":false}` and a `Retry-After` header in whole seconds, rounded up.

- `create_app(limiter)` builds the same app around any limiter here. `Retry-After` is left out if the limiter says the request can never be allowed.
- The limit is kept in one process, so with several workers or servers each has its own. Use `RedisTokenBucket` to share one.
- `--no-proxy-headers` makes the client address the one that connected. Without it, uvicorn lets a caller on the same machine choose its address with `X-Forwarded-For`, and so escape the limit. Behind a reverse proxy, all callers share the proxy's address unless uvicorn is told to trust its headers.

</details>

<details>
<summary><strong>Run the tests</strong>: Python, Java, the live page, and the one test that needs a real Redis</summary>

### Run the tests

From the repository root:

```sh
pip install -r requirements-dev.txt
python -m unittest discover -s tests -v
```

This runs the Python tests. Where a JDK is found, it also checks that Java and Python give the same answers to the same random calls; without one that test is skipped. The requirements file brings the packages for the Redis and web demo tests; no Redis server is needed, as `fakeredis` runs the script in memory. Without those packages the Redis tests in `tests/test_redis_token_bucket.py` are skipped, and `tests/test_web_demo.py` fails because FastAPI is missing.

`tests/test_redis_real.py` runs against a real Redis server and has not been run yet. To run it, start a Redis server and:

```sh
RATE_LIMITER_REDIS_URL=redis://localhost:6379/0 python -m unittest discover -s tests -v
```

It writes keys under its own unique prefix and deletes only those.

The Java tests need JDK 21 and no packages. From the repository root:

```sh
javac -d java/out -sourcepath java:tests/java tests/java/RunTests.java
java -cp java/out RunTests
```

They run the same shared cases, print each failure and a count, and exit with 1 if anything failed.

The [live page](https://yashk3105.github.io/rate-limiter/) runs a small JavaScript copy of the two limiters in your browser (`docs/limiter.js`), for the pictures only. It is checked against the same shared cases, with Node.js:

```sh
node tests/demo.mjs
```

</details>

<details>
<summary><strong>How it works inside</strong>: Idle clients, rounding and the shared test cases</summary>

### How it works inside

### Idle clients

Both in-process limiters drop the state of clients that no longer affect any answer, so memory follows the clients recently in use, not every client ever seen. `client_count()` returns how many are kept.

- There is no background thread. Each `allow` call checks two stored clients, in turn, so removal happens only while calls are being made: with no traffic, nothing is freed.
- An idle client can therefore stay for a while: up to one pass over all stored clients.
- **Trade-off with a clock going backwards:** a forgotten client's own latest time is lost. Instead the limiter keeps one time, the latest at which it removed anyone, and a client it has no state for starts no earlier than that. So if the clock jumps back, a client that is new or was forgotten gets no refill or expiry until the clock passes that time, even if it was never seen before. A forgotten client also keeps the full limit it had when removed, where a kept one might have had less at the earlier time.
- With a clock that never goes backwards, such as `time.monotonic`, forgetting a client changes no answer.

### Rounding

These rules are for the token bucket.

Waiting exactly `retry_after` is enough, also with a large clock value such as Unix time. The Java version must do the same:

- A clock value around 1.8e9 can only change in steps of about 0.24 microseconds, so `now + wait` may round to just before the bucket is full enough. When refusing, take `ready = latest + (cost - tokens) / refill_per_second`, where `latest` is the latest time seen. While the refill at `ready` is still short of `cost`, move `ready` later: by one ulp first (`Math.ulp`), doubling each time. `retry_after` is the larger of `ready - latest` and the plain wait.
- Allow a call if `tokens + slack >= cost`, where `slack` is `max(1e-9, 4 * ulp(capacity))`. It covers rounding in the token arithmetic only, never the clock.
- Subtract `cost` without clamping at 0, so the slack is repaid and cannot add up over many calls. `remaining` is `floor(tokens + slack)`, at least 0.

The sliding window follows the same aim:

- A logged call at `time` has expired when `latest - time >= window_seconds`.
- When refusing, take `ready = time + window_seconds` for the last call that has to expire. Move it later, by one ulp first and doubling, while `ready - time < window_seconds`.
- `retry_after` is `ready - latest`, moved later the same way while `latest + retry_after < ready`.
- Costs are added exactly (`Fraction` here, `BigDecimal` in Java), so the sum never drifts. Allow a call if `used + cost <= limit + slack`, where `slack` is `max(1e-9, 4 * ulp(limit))`. `remaining` is `floor(limit + slack - used)`, at least 0.

### Shared cases

`shared-cases/token_bucket.json` holds the general cases. The Python and Java tests both read it.

```json
{"cases": [
  {"name": "burst then refused", "capacity": 2, "refill_per_second": 1,
   "steps": [
     {"at": 0, "client": "a", "cost": 2, "allowed": true,  "remaining": 0, "retry_after": 0},
     {"at": 0, "client": "a",            "allowed": false, "remaining": 0, "retry_after": 1}
   ]}
]}
```

- Each case starts with a new limiter built from its `capacity` and `refill_per_second`.
- Steps run in order. `at` is what the clock returns for that step, in seconds, and may go backwards.
- `client` and `cost` are the arguments to `allow`. `cost` defaults to 1.
- `allowed`, `remaining` and `retry_after` are the expected result. `retry_after` is `null` for "never". Compare numbers to 6 decimal places.

`shared-cases/sliding_window.json` has the same format, except that each case has `limit` and `window_seconds` instead of `capacity` and `refill_per_second`.

### Python and Java compared

| | Python | Java |
| --- | --- | --- |
| Needs | Python 3.9 or later | JDK 21 |
| Token bucket and sliding window, one process | Yes | Yes |
| Shared limit through Redis | Yes | No |
| Web demo | Yes | No |
| Speed | Measured, see [Benchmark](#benchmark) | Not measured |
| Lock | `threading.Lock`, one per limiter | `synchronized` on one object per limiter |
| Exact sums in the window | `Fraction` | `BigDecimal` |
| Invalid value | `ValueError` | `IllegalArgumentException` |
| Client | Any hashable value (`str` only for Redis) | Any object but `null` |
| `remaining` | `int` | `long`, stops at `Long.MAX_VALUE` |
| Tests | `unittest` | A small runner, `tests/java/RunTests.java` |

Both run the cases in `shared-cases/`, and `tests/test_java_matches_python.py` compares their answers, including `client_count`, on random calls.

</details>

<details>
<summary><strong>Trade-offs</strong>: what each choice gained and gave up</summary>

### Trade-offs

The choice of algorithm is under [Which one to use](#which-one-to-use).

| Choice | Gained | Given up |
| --- | --- | --- |
| State in the process | No network call and nothing else to run | Each process has its own limit, and a restart forgets it |
| State in Redis | One limit for all servers | A network call per request, and Redis to run |
| One lock per limiter | Simple to check: a call reads the clock and updates in one step | Calls on one limiter run one at a time |
| Forget idle clients during calls | No background thread to start or stop | Nothing is freed while there is no traffic |
| Refuse when Redis is down (default) | The limit holds | An outage of Redis refuses limited requests |
| Time from the Redis server | Servers need not agree on the time | The limit follows that server's clock |
| Clock passed in (in process) | Tests never sleep | The caller must pick a good one, such as `time.monotonic` |

</details>

<details>
<summary><strong>What can fail</strong>: ten things that can go wrong, and what to do</summary>

### What can fail

| What happens | Result | What to do |
| --- | --- | --- |
| The process restarts | In-process limiters start again with every client at its full limit | Use Redis if that matters |
| Several workers or servers, limiting in process | A client gets a separate limit from each | Use `RedisTokenBucket` |
| The clock jumps back | No refill or expiry until it passes the latest time seen | Use a clock that never goes backwards |
| The clock jumps forward | Buckets refill and logged calls expire early | The same |
| Very many different clients at once | Memory grows with them; there is no cap on the number | Limit what counts as a client |
| Redis counts as down: unreachable, slow, or one of the cases under [When Redis is down](#when-redis-is-down) | Refused, or allowed with `fail_open=True`; see [When Redis is down](#when-redis-is-down) | Watch for the logged warning |
| A reply from Redis is lost | The call may have been charged although the caller saw a failure | Accept it; `connect` does not retry |
| Redis fails over or evicts a key | Recent use can be forgotten, so more gets through for a while | See [Limits](#limits) |
| A wrong password, a missing permission, or an error reply that does not count as down | The error is raised to the caller | Handle it, and fix the setup |
| Many users behind one address (web demo) | They share one limit | Pick the client by something better, such as an account |

</details>

<details>
<summary><strong>Questions and answers</strong>: why two algorithms, why a Lua script, how to test time without sleeping, and more</summary>

### Questions and answers

**Why two algorithms?** The token bucket keeps two numbers per client and allows bursts. The sliding window log holds the limit in every span of time but grows with use.

**Could a sliding window be cheaper?** A common way is to keep counts for the current and previous fixed windows and estimate from them. It is not built here.

**How do several servers share a limit?** They use the same Redis. One Lua script reads, refills, takes and writes, and Redis runs it atomically, so two servers cannot both spend the same token.

**Why a Lua script and not read then write?** Between the read and the write another server could spend the same tokens. The script does both in one round trip with no retry loop.

**Why one lock and not one per client?** It is simpler, and each call also checks other clients to see whether they are idle. If the lock became a bottleneck, clients could be split over several limiters by a hash of the name. Contention has not been measured.

**How do you test time without sleeping?** The clock is an argument, so a test sets the time it wants. Without a `clock`, the Redis limiter uses the server's time.

**Why is `retry_after` not just the missing tokens divided by the rate?** At large clock values the addition can round to slightly too early, so it is moved later until waiting that long is enough. See [Rounding](#rounding).

**What if one request costs more than the limit?** It is refused, takes nothing, and `retry_after` says never (`None`, or `null` in Java).

**How would you scale past one Redis?** Each call uses one key, so clients could be spread over several. This has not been built or tested.

**What is missing for production?** A run of the tests against a real Redis, metrics, rate-limit headers other than `Retry-After`, a cap on tracked clients, and measurements under concurrent load.

</details>

## The 2-minute explanation

A rate limiter answers one question: may this client make this request now, and if not, when should it try again? The interface is `allow(client, cost)`, which returns whether it was allowed, how much is left and how long to wait.

I built two algorithms. A token bucket gives each client a bucket that refills steadily, and a request takes tokens from it. It needs two numbers per client and allows bursts, but over one window it can let through nearly twice the limit. A sliding window log records each allowed call and counts those still inside the window. It holds the limit, apart from a tiny rounding slack, but its memory grows with use.

Both exist in Python and Java, run the same JSON cases and are compared on random calls. In one process a single lock makes them safe for threads, and idle clients are dropped a couple at a time during normal calls, so there is no background thread. The clock is passed in, so tests never sleep.

For several servers, the Python token bucket can keep its state in Redis. One Lua script does the check and the update atomically, using the time of the Redis server. If Redis counts as down (unreachable, too slow, or for example still loading its data), calls are refused by default, and allowing them is an explicit option. A wrong password is raised as an error.

A small FastAPI demo turns a refusal into a 429 with `Retry-After`. The main limits: the Redis version has not been run against a real Redis server, it has only the token bucket, and speed was measured only for Python, on one thread.
