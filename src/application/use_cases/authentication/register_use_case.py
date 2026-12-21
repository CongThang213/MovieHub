from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from config.logging_config import logger
from src.application.exceptions.auth_exceptions import UserAlreadyExistsError
from src.domain.enums.account_type import AccountType
from src.domain.models.user import User
from src.domain.repositories.user_repository import UserRepository
from src.infrastructure.security.password_hasher import PasswordHasher


def normalize_email(email: str) -> str:
    return email.strip().lower()


class RegisterUseCase:
    """Create a customer account with a bcrypt-hashed password."""

    def __init__(
        self,
        user_repository: UserRepository,
        password_hasher: PasswordHasher,
        sessionmaker: async_sessionmaker[AsyncSession],
    ) -> None:
        self._users = user_repository
        self._hasher = password_hasher
        self._sessionmaker = sessionmaker

    async def execute(self, user: User, password: str) -> User:
        user.email = normalize_email(user.email)
        # Self-registration can only ever create an active customer
        user.account_type = AccountType.CUSTOMER
        user.is_active = True
        user.password_hash = await self._hasher.hash(password)

        try:
            async with self._sessionmaker() as session:
                created = await self._users.create(user, session)
                await session.commit()
        except IntegrityError:
            # The unique constraint on email decides, so concurrent sign-ups are safe
            raise UserAlreadyExistsError(email=user.email)
        logger.info(f"Registered user {created.id}")
        return created
