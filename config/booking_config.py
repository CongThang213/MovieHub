from pydantic_settings import BaseSettings, SettingsConfigDict


class BookingSettings(BaseSettings):
    """Seat hold rules for unpaid bookings."""

    # An unpaid (status=created) booking holds its seats this long, then expires.
    hold_minutes: int = 15
    # An unpaid booking with a payment started less than this many minutes ago is NOT
    # expired, so a customer who is on the payment page keeps the seats.
    payment_grace_minutes: int = 15
    # How often the background job sweeps expired holds.
    expiry_sweep_seconds: int = 60

    model_config = SettingsConfigDict(
        env_prefix="BOOKING_",
        case_sensitive=False,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )
