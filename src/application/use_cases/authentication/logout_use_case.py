from src.infrastructure.security.token_service import TokenClaims
from src.infrastructure.security.token_store import TokenStore


class LogoutUseCase:
    """Revoke the caller's session: the access token until it would have expired,
    and the whole token family, which also kills the matching refresh token."""

    def __init__(self, token_store: TokenStore, refresh_ttl_seconds: int) -> None:
        self._store = token_store
        self._refresh_ttl = refresh_ttl_seconds

    async def execute(self, access_claims: TokenClaims) -> None:
        await self._store.revoke_token(access_claims.jti, access_claims.seconds_left)
        await self._store.revoke_family(access_claims.fid, self._refresh_ttl)
