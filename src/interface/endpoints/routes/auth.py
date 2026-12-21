from typing import Annotated

from fastapi import APIRouter, Depends, Request, status

from config.logging_config import logger
from src.application.exceptions.auth_exceptions import AuthenticationError
from src.application.use_cases.authentication.login_use_case import LoginUseCase
from src.application.use_cases.authentication.logout_use_case import LogoutUseCase
from src.application.use_cases.authentication.refresh_token_use_case import (
    RefreshTokenUseCase,
)
from src.application.use_cases.authentication.register_use_case import RegisterUseCase
from src.application.use_cases.image.finalize_temp_image_use_case import (
    FinalizeTempImagesUseCase,
)
from src.application.use_cases.user.get_user_use_case import GetUserUseCase
from src.domain.enums.image_type import ImageType
from src.infrastructure.security.token_service import TokenPair
from src.interface.endpoints.dependencies.auth_dependencies import (
    TokenData,
    get_current_user,
    get_login_use_case,
    get_logout_use_case,
    get_refresh_token_use_case,
    get_register_use_case,
)
from src.interface.endpoints.dependencies.image_dependencies import (
    get_finalize_temp_images_use_case,
)
from src.interface.endpoints.dependencies.rate_limit import (
    limit_login,
    limit_refresh,
    limit_register,
)
from src.interface.endpoints.dependencies.user_dependencies import get_get_user_use_case
from src.interface.endpoints.schemas.auth_schemas import (
    LoginRequest,
    RefreshRequest,
    SignUpRequest,
    TokenResponse,
)
from src.interface.endpoints.schemas.common_schemas import MessageResponse
from src.interface.endpoints.schemas.mappers.auth_schema_mappers import (
    AuthSchemaMappers,
)
from src.interface.endpoints.schemas.mappers.user_schema_mappers import (
    UserSchemaMappers,
)
from src.interface.endpoints.schemas.user_schemas import UserProfileResponse

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _token_response(pair: TokenPair) -> TokenResponse:
    return TokenResponse(
        access_token=pair.access_token,
        refresh_token=pair.refresh_token,
        expires_in=pair.access_expires_in,
    )


@router.post(
    "/register",
    response_model=UserProfileResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new customer account",
    description="Creates a customer account (the role cannot be chosen by the client). "
    "Rate limited per IP. Password: 8-72 bytes with upper/lower case, digit and special character.",
    dependencies=[Depends(limit_register)],
)
async def register(
    request: SignUpRequest,
    register_use_case: Annotated[RegisterUseCase, Depends(get_register_use_case)],
    finalize_image_use_case: Annotated[
        FinalizeTempImagesUseCase, Depends(get_finalize_temp_images_use_case)
    ],
) -> UserProfileResponse:
    user = AuthSchemaMappers.to_domain(request.user)
    domain_user = await register_use_case.execute(
        user=user, password=request.user.password
    )

    avatar_url = None
    if request.image and request.image.temp_public_ids:
        finalized_images = await finalize_image_use_case.execute(
            temp_image_ids=request.image.temp_public_ids, owner_id=domain_user.id
        )
        logger.info(f"Finalized {len(finalized_images)} image(s) for new user")
        avatars = [img for img in finalized_images if img.type == ImageType.AVATAR]
        if avatars:
            avatar_url = avatars[0].url

    user_response = AuthSchemaMappers.to_user_response(
        domain_user, avatar_url=avatar_url
    )
    return UserProfileResponse.model_validate({"user": user_response})


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Log in with email and password",
    description="Returns a 15-minute access token and a 7-day single-use refresh token. "
    "A wrong email and a wrong password give the same 401. Rate limited per IP.",
    dependencies=[Depends(limit_login)],
)
async def login(
    request: LoginRequest,
    login_use_case: Annotated[LoginUseCase, Depends(get_login_use_case)],
) -> TokenResponse:
    pair = await login_use_case.execute(str(request.email), request.password)
    return _token_response(pair)


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Exchange a refresh token for a new token pair",
    description="The refresh token is rotated: it works once. Reusing a spent refresh token "
    "is rejected and revokes that whole login session. Rate limited per IP.",
    dependencies=[Depends(limit_refresh)],
)
async def refresh(
    request: RefreshRequest,
    refresh_use_case: Annotated[
        RefreshTokenUseCase, Depends(get_refresh_token_use_case)
    ],
) -> TokenResponse:
    pair = await refresh_use_case.execute(request.refresh_token)
    return _token_response(pair)


@router.post(
    "/logout",
    response_model=MessageResponse,
    summary="Log out (revoke the current session)",
    description="Blacklists the access token until it would have expired and revokes the "
    "login session, so its refresh token stops working too.",
)
async def logout(
    request: Request,
    _user: Annotated[TokenData, Depends(get_current_user)],
    logout_use_case: Annotated[LogoutUseCase, Depends(get_logout_use_case)],
) -> MessageResponse:
    claims = getattr(request.state, "token_claims", None)
    if claims is None:
        raise AuthenticationError("Invalid authentication token")
    await logout_use_case.execute(claims)
    return MessageResponse(message="Logged out")


@router.get(
    "/me",
    response_model=UserProfileResponse,
    summary="Get the authenticated user",
)
async def me(
    current_user: Annotated[TokenData, Depends(get_current_user)],
    get_user_use_case: Annotated[GetUserUseCase, Depends(get_get_user_use_case)],
) -> UserProfileResponse:
    user = await get_user_use_case.execute(user_id=current_user.user_id)
    return UserProfileResponse(user=UserSchemaMappers.to_user_response(user))
