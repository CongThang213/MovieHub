from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from config.logging_config import logger
from src.application.exceptions.auth_exceptions import AuthenticationError
from src.domain.exceptions.user_exceptions import UserNotFoundException
from src.domain.repositories.user_repository import UserRepository
from src.infrastructure.security.token_service import REFRESH, TokenPair, TokenService
from src.infrastructure.security.token_store import TokenStore

INVALID = "Invalid authentication token"


class RefreshTokenUseCase:
    """Rotate a refresh token.

    Each refresh token works once. Using it marks it as spent and returns a new pair
    in the same family. If a spent token shows up again, someone is replaying a stolen
    token, so the whole family (all tokens of that login) is revoked.
    """

    def __init__(
        self,
        token_service: TokenService,
        token_store: TokenStore,
        user_repository: UserRepository,
        sessionmaker: async_sessionmaker[AsyncSession],
        refresh_ttl_seconds: int,
    ) -> None:
        self._tokens = token_service
        self._store = token_store
        self._users = user_repository
        self._sessionmaker = sessionmaker
        self._refresh_ttl = refresh_ttl_seconds

    async def execute(self, refresh_token: str) -> TokenPair:
        claims = self._tokens.decode(refresh_token, REFRESH)

        if await self._store.is_family_revoked(claims.fid):
            raise AuthenticationError(INVALID)

        # Atomic: only the first use of this token succeeds
        if not await self._store.consume_refresh(claims.jti, claims.seconds_left):
            logger.warning(f"Refresh token reuse detected; revoking family {claims.fid}")
            await self._store.revoke_family(claims.fid, self._refresh_ttl)
            raise AuthenticationError(INVALID)

        async with self._sessionmaker() as session:
            try:
                user = await self._users.get_by_id(claims.sub, session)
            except UserNotFoundException:
                raise AuthenticationError(INVALID)
        if not user.is_active:
            raise AuthenticationError(INVALID)

        return self._tokens.issue_pair(user.id, family_id=claims.fid)
