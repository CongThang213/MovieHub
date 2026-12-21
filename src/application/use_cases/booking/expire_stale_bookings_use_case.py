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
    ):
        self._booking_repository = booking_repository
        self._sessionmaker = sessionmaker
        self._hold = timedelta(minutes=hold_minutes)

    async def execute(self) -> int:
        cutoff = datetime.now() - self._hold
        async with self._sessionmaker() as session:
            expired = await self._booking_repository.expire_stale_holds(
                session, cutoff
            )
            await session.commit()
        if expired:
            logger.info(f"Expired {expired} unpaid booking(s); seats released")
        return expired
