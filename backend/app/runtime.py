import asyncio
from time import time
from typing import cast

import httpx
from fastapi import HTTPException, Request
from redis.asyncio import Redis
from redis.exceptions import RedisError

from .config import Settings
from .db import create_sessions
from .inference.routing import Router
from .observability import Metrics

# Keep increment and expiry atomic if the worker dies or a connection drops.
_INCREMENT = """
local n = redis.call('INCR', KEYS[1])
if n == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return n
"""


class Limits:
    def __init__(self, redis: Redis | None):
        self.redis = redis
        self.local: dict[str, tuple[int, int]] = {}
        self.next_cleanup = 0

    async def charge(self, key: str, limit: int, period: int = 60) -> None:
        now = int(time())
        ttl = period - now % period
        bucket = f"gateway:{key}:{now // period}"
        if self.redis:
            try:
                n = int(await self.redis.eval(_INCREMENT, 1, bucket, str(ttl)))
            except RedisError as exc:
                raise HTTPException(503, "Admission service unavailable") from exc
        else:
            if now >= self.next_cleanup:
                self.local = {k: v for k, v in self.local.items() if v[1] > now}
                self.next_cleanup = now + 60
            n = self.local.get(bucket, (0, 0))[0] + 1
            self.local[bucket] = (n, now + ttl)
        if n > limit:
            raise HTTPException(
                429, "Rate limit or quota exceeded", headers={"Retry-After": str(ttl)}
            )


class Runtime:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.sessions = create_sessions(settings.database_url)
        self.redis = (
            Redis.from_url(settings.redis_url, socket_timeout=3, socket_connect_timeout=3)
            if settings.redis_url
            else None
        )
        self.limits = Limits(self.redis)
        self.metrics = Metrics()
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(settings.timeout_seconds, connect=4),
            trust_env=False,
            follow_redirects=False,
        )
        self.router = Router(self.client, settings, self.metrics)
        self.in_flight = 0
        self.dummy_hash = ""
        self.password_slots = asyncio.Semaphore(4)

    async def close(self) -> None:
        await self.client.aclose()
        if self.redis:
            await self.redis.aclose()
        await self.sessions.kw["bind"].dispose()


def runtime(request: Request) -> Runtime:
    return cast(Runtime, request.app.state.runtime)
