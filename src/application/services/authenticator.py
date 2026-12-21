from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.application.exceptions.auth_exceptions import AuthenticationError
from src.domain.exceptions.user_exceptions import UserNotFoundException
from src.domain.models.user import User
from src.domain.repositories.user_repository import UserRepository
from src.infrastructure.security.token_service import ACCESS, TokenClaims, TokenService
from src.infrastructure.security.token_store import TokenStore

INVALID = "Invalid authentication token"


@dataclass(frozen=True)
class AuthenticatedUser:
    user: User
    claims: TokenClaims


class Authenticator:
    """Turns a Bearer access token into a user.

    The identity comes from the signed token, but the role and the active flag are
    always read from the database, so a demoted or disabled user loses access
    immediately and nothing the client sends can grant a role.
    """

    def __init__(
        self,
        token_service: TokenService,
        token_store: TokenStore,
        user_repository: UserRepository,
        sessionmaker: async_sessionmaker[AsyncSession],
    ):
        self._tokens = token_service
        self._store = token_store
        self._users = user_repository
        self._sessionmaker = sessionmaker

    async def authenticate(self, token: str) -> AuthenticatedUser:
        claims = self._tokens.decode(token, ACCESS)
        if await self._store.is_revoked(claims.jti, claims.fid):
            raise AuthenticationError(INVALID)
        async with self._sessionmaker() as session:
            try:
                user = await self._users.get_by_id(claims.sub, session)
            except UserNotFoundException:
                raise AuthenticationError(INVALID)
        if not user.is_active:
            raise AuthenticationError(INVALID)
        return AuthenticatedUser(user=user, claims=claims)
