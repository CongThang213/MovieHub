from functools import lru_cache

from dependency_injector.wiring import Provide, inject
from fastapi import Depends, Request

from config.app_config import AppSettings
from src.containers import AppContainer
from src.infrastructure.security.client_ip import client_ip, parse_trusted_proxies
from src.infrastructure.security.rate_limiter import RateLimiter

_parse = lru_cache(maxsize=8)(parse_trusted_proxies)


def request_ip(request: Request, settings: AppSettings) -> str:
    """Client IP honouring TRUSTED_PROXIES (X-Forwarded-For only from trusted proxies)."""
    return client_ip(request, _parse(settings.auth.trusted_proxies))


def _limit_by_ip(scope: str, limit_attr: str, window_attr: str):
    """Dependency that counts requests per client IP and answers 429 over the limit.

    Limits are read from settings on every call (env-configurable)."""

    @inject
    async def dependency(
        request: Request,
        limiter: RateLimiter = Depends(Provide[AppContainer.auth.rate_limiter]),
        settings: AppSettings = Depends(Provide[AppContainer.config]),
    ) -> None:
        auth = settings.auth
        ip = request_ip(request, settings)
        await limiter.enforce(
            scope, ip, getattr(auth, limit_attr), getattr(auth, window_attr)
        )

    return dependency


# Module-level so dependency-injector wiring can find the @inject functions
limit_register = _limit_by_ip("register", "register_limit", "register_window_seconds")
limit_login = _limit_by_ip("login", "login_limit", "login_window_seconds")
limit_refresh = _limit_by_ip("refresh", "refresh_limit", "refresh_window_seconds")
