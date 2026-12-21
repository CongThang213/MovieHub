from pydantic_settings import BaseSettings, SettingsConfigDict


class EnvironmentSettings(BaseSettings):
    """Deployment environment and safety switches.

    Reads ENVIRONMENT and FAKE_AUTH_ENABLED. Fake auth is OFF by default and is
    meant only for local demos and automated tests.
    """

    environment: str = "development"
    fake_auth_enabled: bool = False

    model_config = SettingsConfigDict(
        env_prefix="",
        case_sensitive=False,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def is_production(self) -> bool:
        return self.environment.strip().lower() in {"production", "prod"}

    def validate_safety(self) -> None:
        """Refuse to run with fake auth in production."""
        if self.is_production and self.fake_auth_enabled:
            raise RuntimeError(
                "FAKE_AUTH_ENABLED=true is not allowed when ENVIRONMENT=production. "
                "Refusing to start."
            )
