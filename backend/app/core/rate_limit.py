"""Small in-process rate limiter for the endpoints anyone can hammer.

The production nginx config has limits, but the Render deployment talks to
FastAPI directly, so login, sign-up and the contact form need their own brake.

Two keys matter:
- the account being attacked (login is limited per email, so spreading guesses
  across IPs does not help), and
- the caller's address (sign-up / contact floods).

Behind the Next.js rewrite proxy every browser request can arrive from the
same address, so the per-address budgets are deliberately generous: they cap
floods, not normal use. State is per process, which matches the single
instance this API runs as; move it to Redis before scaling out.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status


class RateLimiter:
    def __init__(self, limit: int, window_seconds: int):
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def _prune(self, key: str, now: float) -> deque[float]:
        hits = self._hits[key]
        while hits and now - hits[0] >= self.window:
            hits.popleft()
        if not hits:
            # Keep the dict from growing with every address ever seen.
            self._hits.pop(key, None)
            hits = self._hits[key]
        return hits

    def blocked(self, key: str) -> int:
        """Seconds until `key` may try again, or 0 if it is under the limit."""
        now = time.monotonic()
        hits = self._prune(key, now)
        if len(hits) >= self.limit:
            return max(1, int(self.window - (now - hits[0])))
        return 0

    def hit(self, key: str) -> None:
        now = time.monotonic()
        self._prune(key, now).append(now)

    def check_and_hit(self, key: str) -> None:
        retry = self.blocked(key)
        if retry:
            raise too_many(retry)
        self.hit(key)

    def reset(self, key: str | None = None) -> None:
        if key is None:
            self._hits.clear()
        else:
            self._hits.pop(key, None)


def too_many(retry_after: int) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Too many attempts. Please wait a few minutes and try again.",
        headers={"Retry-After": str(retry_after)},
    )


def client_key(request: Request) -> str:
    return request.client.host if request.client else "unknown"


# Failed sign-ins against one account: 10 per 15 minutes.
login_failures_per_email = RateLimiter(limit=10, window_seconds=15 * 60)
# Any sign-in attempts from one address: generous, because of the proxy.
login_attempts_per_client = RateLimiter(limit=100, window_seconds=5 * 60)
register_per_client = RateLimiter(limit=50, window_seconds=60 * 60)
contact_per_client = RateLimiter(limit=20, window_seconds=60 * 60)

ALL_LIMITERS = (
    login_failures_per_email,
    login_attempts_per_client,
    register_per_client,
    contact_per_client,
)


def reset_all() -> None:
    for limiter in ALL_LIMITERS:
        limiter.reset()
