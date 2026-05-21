"""Redis-backed sliding window rate limiter.

This module implements a sliding window rate limiter using Redis sorted sets.
Each caller gets a Redis key whose members are request timestamps scored by the
same timestamp value. For every request, the limiter removes timestamps older
than the current window, counts the remaining timestamps, and accepts the new
request only when the count is below the configured limit. Because the window is
measured from "now" instead of from a wall-clock bucket, it avoids the fixed
window burst problem where clients can double-dip at minute boundaries. Redis
keeps the state compact by expiring the sorted set shortly after the window
passes. The implementation is framework-agnostic and can be imported without
FastAPI: `from app.rate_limiter import SlidingWindowRateLimiter`.

Time complexity is O(log N) per request for sorted-set insertion/removal work,
with N bounded by the number of requests retained in the active window. Space
complexity is O(W*R), where W is the number of active windows/keys and R is the
maximum number of requests retained per key per window.
"""

from __future__ import annotations

from dataclasses import dataclass
import time
from uuid import uuid4


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after: int


class SlidingWindowRateLimiter:
    """Sliding window limiter backed by Redis sorted sets."""

    def __init__(self, redis_client, limit: int = 10, window_seconds: int = 60, prefix: str = "rate") -> None:
        self.redis = redis_client
        self.limit = limit
        self.window_seconds = window_seconds
        self.prefix = prefix

    async def allow(self, identifier: str) -> RateLimitResult:
        now = time.time()
        window_start = now - self.window_seconds
        key = f"{self.prefix}:{identifier}"

        await self.redis.zremrangebyscore(key, 0, window_start)
        request_count = await self.redis.zcard(key)

        if request_count >= self.limit:
            oldest = await self.redis.zrange(key, 0, 0, withscores=True)
            retry_after = self._retry_after(now, oldest)
            return RateLimitResult(
                allowed=False,
                limit=self.limit,
                remaining=0,
                retry_after=retry_after,
            )

        member = f"{now:.6f}:{uuid4().hex}"
        await self.redis.zadd(key, {member: now})
        await self.redis.expire(key, self.window_seconds + 1)

        remaining = max(self.limit - request_count - 1, 0)
        return RateLimitResult(
            allowed=True,
            limit=self.limit,
            remaining=remaining,
            retry_after=0,
        )

    def _retry_after(self, now: float, oldest: list[tuple[bytes | str, float]]) -> int:
        if not oldest:
            return self.window_seconds
        oldest_score = float(oldest[0][1])
        wait = int((oldest_score + self.window_seconds) - now)
        return max(wait, 1)
