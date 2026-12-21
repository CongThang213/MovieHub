from dependency_injector import containers, providers

from src.application.services.authenticator import Authenticator
from src.application.use_cases.authentication.login_use_case import LoginUseCase
from src.application.use_cases.authentication.logout_use_case import LogoutUseCase
from src.application.use_cases.authentication.refresh_token_use_case import (
    RefreshTokenUseCase,
)
from src.application.use_cases.authentication.register_use_case import RegisterUseCase
from src.infrastructure.security.password_hasher import PasswordHasher
from src.infrastructure.security.rate_limiter import LoginAttemptTracker, RateLimiter
from src.infrastructure.security.token_service import TokenService
from src.infrastructure.security.token_store import TokenStore


class AuthContainer(containers.DeclarativeContainer):
    """Authentication: hashing, JWTs, revocation, rate limiting and the auth use cases."""

    config = providers.Dependency()
    redis = providers.DependenciesContainer()
    repositories = providers.DependenciesContainer()
    database = providers.DependenciesContainer()

    password_hasher = providers.Singleton(
        PasswordHasher, rounds=config.provided.auth.bcrypt_rounds
    )
    token_service = providers.Singleton(TokenService, settings=config.provided.auth)
    token_store = providers.Singleton(TokenStore, redis_service=redis.redis_service)
    rate_limiter = providers.Singleton(RateLimiter, redis_service=redis.redis_service)
    login_attempts = providers.Singleton(
        LoginAttemptTracker, redis_service=redis.redis_service
    )

    authenticator = providers.Singleton(
        Authenticator,
        token_service=token_service,
        token_store=token_store,
        user_repository=repositories.user_repository,
        sessionmaker=database.sessionmaker,
    )

    register_use_case = providers.Factory(
        RegisterUseCase,
        user_repository=repositories.user_repository,
        password_hasher=password_hasher,
        sessionmaker=database.sessionmaker,
    )
    login_use_case = providers.Factory(
        LoginUseCase,
        user_repository=repositories.user_repository,
        password_hasher=password_hasher,
        token_service=token_service,
        attempts=login_attempts,
        sessionmaker=database.sessionmaker,
    )
    refresh_token_use_case = providers.Factory(
        RefreshTokenUseCase,
        token_service=token_service,
        token_store=token_store,
        user_repository=repositories.user_repository,
        sessionmaker=database.sessionmaker,
        refresh_ttl_seconds=config.provided.auth.refresh_ttl_seconds,
    )
    logout_use_case = providers.Factory(
        LogoutUseCase,
        token_store=token_store,
        refresh_ttl_seconds=config.provided.auth.refresh_ttl_seconds,
    )
