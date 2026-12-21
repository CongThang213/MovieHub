import hashlib
from dataclasses import dataclass

from src.application.exceptions.auth_exceptions import RateLimitExceededError
from src.infrastructure.services.redis_service import RedisService


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    count: int
    retry_after: int  # seconds until the window resets


class RateLimiter:
    """Fixed-window counter in Redis (INCR + EXPIRE)."""

    def __init__(self, redis_service: RedisService):
        self._redis = redis_service

    async def hit(self, scope: str, identifier: str, limit: int, window: int) -> RateLimitResult:
        client = self._redis.client
        key = f"rl:{scope}:{identifier}"
        count = await client.incr(key)
        if count == 1:
            await client.expire(key, window)
        ttl = await client.ttl(key)
        if ttl < 0:  # key without expiry (e.g. a crash between INCR and EXPIRE)
            await client.expire(key, window)
            ttl = window
        return RateLimitResult(allowed=count <= limit, count=count, retry_after=ttl)

    async def enforce(self, scope: str, identifier: str, limit: int, window: int) -> None:
        result = await self.hit(scope, identifier, limit, window)
        if not result.allowed:
            raise RateLimitExceededError(retry_after=result.retry_after)


def slowdown_seconds(failures: int) -> float:
    """Delay added to a login attempt after repeated failures for the same email.

    It only slows guessing down; the account is never locked, so a third party
    cannot lock someone else out by typing wrong passwords.
    """
    if failures <= 3:
        return 0.0
    return min(0.25 * 2 ** (failures - 4), 2.0)


class LoginAttemptTracker:
    """Counts recent failed logins per email (hashed key) for the slowdown."""

    WINDOW_SECONDS = 15 * 60

    def __init__(self, redis_service: RedisService):
        self._redis = redis_service

    @staticmethod
    def _key(email: str) -> str:
        return "loginfail:" + hashlib.sha256(email.encode()).hexdigest()

    async def failures(self, email: str) -> int:
        value = await self._redis.client.get(self._key(email))
        return int(value) if value else 0

    async def record_failure(self, email: str) -> None:
        key = self._key(email)
        client = self._redis.client
        await client.incr(key)
        await client.expire(key, self.WINDOW_SECONDS)

    async def reset(self, email: str) -> None:
        await self._redis.client.delete(self._key(email))
