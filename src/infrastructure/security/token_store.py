from src.infrastructure.services.redis_service import RedisService


class TokenStore:
    """Redis-backed revocation list.

    * ``bl:<jti>``  - a single token that must no longer be accepted
    * ``fam:<fid>`` - a whole login session (access + refresh tokens) is revoked

    Entries expire together with the tokens they cover, so the list stays small.
    If Redis is unreachable the calls raise and the request fails (fail closed).
    """

    def __init__(self, redis_service: RedisService):
        self._redis = redis_service

    @property
    def _client(self):
        return self._redis.client

    async def revoke_token(self, jti: str, ttl_seconds: int) -> None:
        await self._client.set(f"bl:{jti}", "1", ex=max(1, ttl_seconds))

    async def consume_refresh(self, jti: str, ttl_seconds: int) -> bool:
        """Mark a refresh token as used. True only for the first caller (atomic SET NX)."""
        return bool(
            await self._client.set(f"bl:{jti}", "1", nx=True, ex=max(1, ttl_seconds))
        )

    async def revoke_family(self, fid: str, ttl_seconds: int) -> None:
        await self._client.set(f"fam:{fid}", "1", ex=max(1, ttl_seconds))

    async def is_revoked(self, jti: str, fid: str) -> bool:
        async with self._client.pipeline(transaction=False) as pipe:
            pipe.exists(f"bl:{jti}")
            pipe.exists(f"fam:{fid}")
            token_hit, family_hit = await pipe.execute()
        return bool(token_hit or family_hit)

    async def is_family_revoked(self, fid: str) -> bool:
        return bool(await self._client.exists(f"fam:{fid}"))
