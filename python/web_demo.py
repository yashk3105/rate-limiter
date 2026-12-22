"""A small web demo: one endpoint limited per client address.

This and nothing else needs FastAPI (requirements-web.txt).
"""
import math
import time

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from token_bucket import TokenBucket


def create_app(limiter):
    """An app whose GET /limited asks `limiter` before answering."""
    app = FastAPI()

    # Not `async`, so FastAPI runs it in a thread and a limiter that waits, such
    # as the Redis one, does not hold up the event loop.
    @app.get("/limited")
    def limited(request: Request):
        client = request.client.host if request.client else "unknown"
        result = limiter.allow(client)
        if result.allowed:
            return {"allowed": True, "remaining": result.remaining}
        headers = {}
        # None means never, so there is no time to give.
        if result.retry_after is not None:
            # HTTP wants whole seconds. Round up so that waiting is enough.
            headers["Retry-After"] = str(max(1, math.ceil(result.retry_after)))
        return JSONResponse({"allowed": False}, status_code=429, headers=headers)

    return app


# What `uvicorn web_demo:app` serves: bursts of 5, then 1 request a second.
app = create_app(TokenBucket(capacity=5, refill_per_second=1, clock=time.monotonic))
