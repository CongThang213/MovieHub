import uuid

from config.logging_config import logger
from src.application.exceptions.auth_exceptions import AuthenticationError
from src.application.services.auth_service import AuthService

FAKE_TOKEN_PREFIX = "fake:"


class FakeAuthService(AuthService):
    """Local stand-in for Firebase auth, for demos and automated tests ONLY.

    Enabled with FAKE_AUTH_ENABLED=true (off by default; the app refuses to start
    with it when ENVIRONMENT=production). It does no real verification.

    Token format: ``fake:<uid>[:<email>[:<account_type>]]`` sent as a Bearer token,
    e.g. ``Bearer fake:admin1:admin@example.com:admin``.
    """

    def sign_up(self, **kwargs) -> str:
        if not kwargs.get("email") or not kwargs.get("password"):
            raise AuthenticationError("Email and password are required for sign up")
        return str(uuid.uuid4())

    def delete_user(self, uid: str) -> None:
        logger.debug(f"[fake auth] delete_user({uid}) is a no-op")

    def generate_password_reset_link(self, email: str) -> dict[str, str]:
        return {"action_url": "http://localhost/fake-reset", "name": email}

    async def validate_token(self, token: str) -> dict:
        if not token.startswith(FAKE_TOKEN_PREFIX):
            raise AuthenticationError("Invalid fake token (expected 'fake:<uid>:...')")
        parts = token[len(FAKE_TOKEN_PREFIX) :].split(":")
        uid = parts[0]
        if not uid:
            raise AuthenticationError("Fake token is missing a user id")
        data: dict = {"uid": uid}
        if len(parts) > 1 and parts[1]:
            data["email"] = parts[1]
        if len(parts) > 2 and parts[2]:
            data["account_type"] = parts[2]
        return data
