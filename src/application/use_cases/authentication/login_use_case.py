import asyncio

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.application.exceptions.auth_exceptions import InvalidCredentialsError
from src.application.use_cases.authentication.register_use_case import normalize_email
from src.domain.exceptions.user_exceptions import UserNotFoundException
from src.domain.repositories.user_repository import UserRepository
from src.infrastructure.security.password_hasher import PasswordHasher
from src.infrastructure.security.rate_limiter import LoginAttemptTracker, slowdown_seconds
from src.infrastructure.security.token_service import TokenPair, TokenService


class LoginUseCase:
    """Email + password -> access/refresh token pair.

    Unknown email, wrong password and disabled account all give the same
    InvalidCredentialsError (and take the same time), so the API does not reveal
    which emails are registered.
    """

    def __init__(
        self,
        user_repository: UserRepository,
        password_hasher: PasswordHasher,
        token_service: TokenService,
        attempts: LoginAttemptTracker,
        sessionmaker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._users = user_repository
        self._hasher = password_hasher
        self._tokens = token_service
        self._attempts = attempts
        self._sessionmaker = sessionmaker

    async def execute(self, email: str, password: str) -> TokenPair:
        email = normalize_email(email)

        # Repeated failures for this email only add a delay; they never lock the account
        delay = slowdown_seconds(await self._attempts.failures(email))
        if delay:
            await asyncio.sleep(delay)

        async with self._sessionmaker() as session:
            try:
                user = await self._users.get_by_email(email, session)
            except UserNotFoundException:
                user = None

        if user is None:
            await self._hasher.verify_dummy(password)
            ok = False
        else:
            ok = await self._hasher.verify(password, user.password_hash) and user.is_active

        if not ok:
            await self._attempts.record_failure(email)
            raise InvalidCredentialsError()

        await self._attempts.reset(email)
        return self._tokens.issue_pair(user.id)  # a new login = a new token family
