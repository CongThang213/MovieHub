from typing import Optional

from dependency_injector.wiring import Provide, inject
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from src.application.exceptions.auth_exceptions import (
    TokenMissingError,
)
from src.application.use_cases.authentication.login_use_case import LoginUseCase
from src.application.use_cases.authentication.logout_use_case import LogoutUseCase
from src.application.use_cases.authentication.refresh_token_use_case import (
    RefreshTokenUseCase,
)
from src.application.use_cases.authentication.register_use_case import RegisterUseCase
from src.containers import AppContainer
from src.domain.enums.account_type import AccountType

# Security scheme for OpenAPI documentation
# Registers the Bearer scheme so Swagger UI shows the Authorize button.
# Real authentication happens in AuthMiddleware.
bearer_scheme = HTTPBearer(auto_error=False)


class TokenData(BaseModel):
    """Data extracted from a validated authentication token"""

    user_id: str
    email: Optional[str] = None
    account_type: Optional[AccountType] = None


@inject
def get_register_use_case(
    use_case: RegisterUseCase = Depends(Provide[AppContainer.auth.register_use_case]),
) -> RegisterUseCase:
    return use_case


@inject
def get_login_use_case(
    use_case: LoginUseCase = Depends(Provide[AppContainer.auth.login_use_case]),
) -> LoginUseCase:
    return use_case


@inject
def get_refresh_token_use_case(
    use_case: RefreshTokenUseCase = Depends(
        Provide[AppContainer.auth.refresh_token_use_case]
    ),
) -> RefreshTokenUseCase:
    return use_case


@inject
def get_logout_use_case(
    use_case: LogoutUseCase = Depends(Provide[AppContainer.auth.logout_use_case]),
) -> LogoutUseCase:
    return use_case


def get_current_user(
    request: Request,
    _credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
) -> TokenData:
    """
    Extract user data that was set by the authentication middleware.

    This function serves two purposes:
        1. Extract user data from request.state (set by middleware)
        2. Tell FastAPI that this endpoint requires authentication (for docs)

    The actual authentication is handled by AuthenticationMiddleware,
    but this dependency makes the docs show the authentication requirement.

    Args:
        request: The FastAPI request object

    Returns:
        TokenData: The user information extracted from the validated token

    Note:
        The token parameter is only used for OpenAPI documentation.
        The actual authentication and token validation is done by the middleware.
    """
    # Check if middleware has set the user data
    if not hasattr(request.state, "user_id"):
        raise TokenMissingError(
            "Authentication required - user data not found in request state"
        )

    return TokenData(
        user_id=request.state.user_id,
        email=getattr(request.state, "email", None),
        account_type=getattr(request.state, "account_type", AccountType.CUSTOMER),
    )
