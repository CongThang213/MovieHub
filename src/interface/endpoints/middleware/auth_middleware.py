from typing import Callable, Optional

from fastapi import FastAPI, Request, Response, HTTPException
from fastapi.security import HTTPBearer
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from config.logging_config import logger
from src.application.exceptions.auth_exceptions import (
    TokenMissingError,
    InsufficientPermissionsError,
    AuthenticationError,
)
from src.domain.exceptions.app_exception import AppException
from src.application.services.authenticator import Authenticator
from src.domain.enums.account_type import AccountType
from src.interface.endpoints.middleware.rbac_config import (
    has_permission,
    translate_method_to_action,
    get_resource_from_path,
    is_public_route,
)
from src.utilities.common_utilities import to_exception_response


async def _extract_token(request: Request) -> Optional[str]:
    """Extract Bearer token from request headers."""
    authorization = request.headers.get("Authorization")
    if not authorization:
        return None

    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None

    return parts[1]


class AuthMiddleware(BaseHTTPMiddleware):
    """
    Middleware that automatically handles authentication and RBAC for protected routes.

    This middleware implements role-based access control (RBAC) to determine if users
    have the required permissions to access specific resources and perform specific actions.

    Uses centralized exception conversion for consistent error responses.
    """

    def __init__(self, app: FastAPI, authenticator_provider: Callable[[], Authenticator]):
        super().__init__(app)
        # Resolved lazily: the authenticator needs the DB/Redis wiring of the container
        self._get_authenticator = authenticator_provider
        self._security = HTTPBearer(auto_error=False)

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """
        Main middleware logic that runs on every request.
        Implements authentication and RBAC permission checking.
        """
        path = request.url.path
        method = request.method

        # Skip authentication for public routes (centrally defined in RBAC config)
        if is_public_route(path, method):
            return await call_next(request)

        # Extract and validate token for protected routes
        try:
            token = await _extract_token(request)
            if not token:
                return to_exception_response(
                    TokenMissingError("Authentication token is required")
                )

            # Verify the JWT, check revocation and load the user. The role comes from
            # the database, never from anything the client sends.
            authenticated = await self._get_authenticator().authenticate(token)
            user_id = authenticated.user.id
            user_role = authenticated.user.account_type

            # Add user data to request state for endpoints to access
            request.state.user_id = user_id
            request.state.email = authenticated.user.email
            request.state.account_type = user_role
            request.state.token_claims = authenticated.claims

            # Perform RBAC permission check
            if not self._check_rbac_permission(path, method, user_role):
                logger.warning(
                    f"Access denied for user {user_id} to {method} {path} - insufficient permissions"
                )

                # Extract resource and action for better error context
                resource_name = get_resource_from_path(path)
                required_action = translate_method_to_action(method)

                return to_exception_response(
                    InsufficientPermissionsError(
                        resource=resource_name, action=required_action
                    )
                )

            logger.debug(
                f"Authenticated request for user {user_id} ({user_role.value}) to {method} {path}"
            )

        except AppException as e:
            logger.warning(
                f"Auth middleware exception: {e.error_code} - {e.message} (Path: {path})"
            )
            return to_exception_response(e)
        except HTTPException as e:
            return JSONResponse(
                status_code=e.status_code,
                content={
                    "error_code": "HTTP_EXCEPTION",
                    "message": str(e.detail),
                    "details": None,
                },
            )
        except Exception as e:
            logger.error(f"Unexpected authentication middleware error: {str(e)}")
            return to_exception_response(AuthenticationError("Authentication failed"))

        # Proceed to the endpoint
        return await call_next(request)

    # noinspection PyMethodMayBeStatic
    def _check_rbac_permission(
        self, path: str, method: str, user_role: AccountType
    ) -> bool:
        """
        Check if the user has permission to access the resource with the given HTTP method.

        Args:
            path: The request URL path
            method: The HTTP method (GET, POST, PUT, DELETE, etc.)
            user_role: The user's account type/role

        Returns:
            bool: True if access is granted, False otherwise
        """
        # Get the resource name from the path
        resource_name = get_resource_from_path(path)
        if not resource_name:
            # Default deny: a path with no RBAC mapping is admin-only
            logger.warning(f"No RBAC mapping for path: {path}; admin only")
            return user_role == AccountType.ADMIN

        # Convert HTTP method to RBAC action
        required_action = translate_method_to_action(method)

        # Check if the user role has permission for this resource and action
        return has_permission(user_role.value, resource_name, required_action)
