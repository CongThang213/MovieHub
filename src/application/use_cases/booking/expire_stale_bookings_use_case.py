from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from config.logging_config import logger
from src.domain.repositories.booking_repository import BookingRepository


class ExpireStaleBookingsUseCase:
    """Cancel unpaid bookings whose seat hold has run out, freeing their seats."""

    def __init__(
        self,
        booking_repository: BookingRepository,
        sessionmaker: async_sessionmaker[AsyncSession],
        hold_minutes: int,
        payment_grace_minutes: int = 15,
    ):
        self._booking_repository = booking_repository
        self._sessionmaker = sessionmaker
        self._hold = timedelta(minutes=hold_minutes)
        self._payment_grace = timedelta(minutes=payment_grace_minutes)

    async def execute(self) -> int:
        now = datetime.now()
        cutoff = now - self._hold
        async with self._sessionmaker() as session:
            expired = await self._booking_repository.expire_stale_holds(
                session,
                cutoff,
                payment_cutoff=now - self._payment_grace,
                max_cutoff=cutoff - self._payment_grace,
            )
            await session.commit()
        if expired:
            logger.info(f"Expired {expired} unpaid booking(s); seats released")
        return expired
