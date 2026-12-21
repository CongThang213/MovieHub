from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Values that must never be used to sign tokens in production.
INSECURE_JWT_SECRETS = {
    "",
    "secret",
    "changeme",
    "change-me",
    "dev-insecure-change-me",
}
MIN_PRODUCTION_SECRET_LENGTH = 32
DEV_JWT_SECRET = "dev-insecure-change-me"


class AuthSettings(BaseSettings):
    """JWT authentication, password hashing and rate-limit settings (env vars)."""

    # Secret used to sign JWTs. The default only exists so a fresh dev clone starts;
    # production refuses to start with it (see validate_for_production).
    jwt_secret: str = Field(default=DEV_JWT_SECRET)
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    bcrypt_rounds: int = 12

    # Rate limits (fixed window, per client IP): register 5/hour, login 5/min, refresh 10/min
    register_limit: int = 5
    register_window_seconds: int = 3600
    login_limit: int = 5
    login_window_seconds: int = 60
    refresh_limit: int = 10
    refresh_window_seconds: int = 60

    # Comma-separated IPs/CIDRs of reverse proxies whose X-Forwarded-For is trusted.
    # Empty (default): X-Forwarded-For is ignored and the socket peer address is used.
    trusted_proxies: str = ""

    model_config = SettingsConfigDict(
        env_prefix="",
        case_sensitive=False,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def refresh_ttl_seconds(self) -> int:
        return self.refresh_token_days * 86400

    @field_validator("jwt_secret", mode="before")
    @classmethod
    def _blank_secret_means_dev_default(cls, value):
        # `JWT_SECRET=` left empty in a .env must not mean "sign with an empty key"
        return value if value and str(value).strip() else DEV_JWT_SECRET

    def validate_for_production(self) -> None:
        secret = self.jwt_secret.strip()
        if secret.lower() in INSECURE_JWT_SECRETS:
            raise RuntimeError(
                "JWT_SECRET is missing or set to a default value; refusing to start "
                "in production."
            )
        if len(secret) < MIN_PRODUCTION_SECRET_LENGTH:
            raise RuntimeError(
                f"JWT_SECRET must be at least {MIN_PRODUCTION_SECRET_LENGTH} characters "
                "in production."
            )
