from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from config.logging_config import logger
from src.application.services.vnpay_refs import payment_id_from_txn_ref
from src.domain.enums.booking_status import BookingStatus
from src.domain.enums.payment_status import PaymentStatus
from src.domain.gateway.payment_gateway import PaymentGateway
from src.domain.repositories.booking_repository import BookingRepository
from src.domain.repositories.booking_seat_repository import BookingSeatRepository
from src.domain.repositories.payment_repository import PaymentRepository


class ProcessVNPayIPNUseCase:
    """Process VNPay's server-to-server payment notification (IPN).

    ``vnp_TxnRef`` is our payment id (see ``vnpay_refs``). The handler is idempotent:
    the payment row is claimed under a lock, so a repeated or concurrent IPN for the
    same payment changes nothing the second time.

    RspCode: 00 ok, 01 order not found, 02 already confirmed, 04 invalid amount,
    97 invalid signature, 99 unknown error (VNPay's documented codes).
    """

    def __init__(
        self,
        payment_gateway: PaymentGateway,
        payment_repository: PaymentRepository,
        booking_repository: BookingRepository,
        booking_seat_repository: BookingSeatRepository,
        sessionmaker: async_sessionmaker[AsyncSession],
    ):
        self._payment_gateway = payment_gateway
        self._payment_repository = payment_repository
        self._booking_repository = booking_repository
        self._booking_seat_repository = booking_seat_repository
        self._sessionmaker = sessionmaker

    async def execute(self, params: dict) -> dict:
        if not self._payment_gateway.verifyPayment(params):
            logger.error("Invalid VNPay signature in IPN")
            return {"RspCode": "97", "Message": "Invalid signature"}

        payment_id = payment_id_from_txn_ref(params.get("vnp_TxnRef"))
        response_code = params.get("vnp_ResponseCode")
        transaction_no = params.get("vnp_TransactionNo")
        try:
            amount = float(params.get("vnp_Amount", 0)) / 100  # VNPay sends amount * 100
        except ValueError:
            return {"RspCode": "04", "Message": "Invalid amount"}

        async with self._sessionmaker() as session:
            try:
                payment = (
                    await self._payment_repository.get_by_id(payment_id, session)
                    if payment_id
                    else None
                )
                if not payment:
                    logger.error(f"IPN for unknown payment ref {params.get('vnp_TxnRef')}")
                    return {"RspCode": "01", "Message": "Order not found"}

                if payment.amount != amount:
                    logger.error(
                        f"IPN amount mismatch for payment {payment.id}: "
                        f"expected {payment.amount}, got {amount}"
                    )
                    return {"RspCode": "04", "Message": "Invalid amount"}

                if not await self._payment_repository.claim_pending(payment.id, session):
                    # Already confirmed/failed by an earlier notification
                    return {"RspCode": "02", "Message": "Order already confirmed"}

                booking = await self._booking_repository.get_by_id(
                    payment.booking_id, session
                )
                if not booking:
                    return {"RspCode": "01", "Message": "Order not found"}

                meta = {**(payment.metadata or {}), "vnp_ipn_response": params}
                now = datetime.now()

                if response_code == "00":
                    if booking.status == BookingStatus.CREATED:
                        await self._confirm(session, booking.id, transaction_no, now)
                    else:
                        # Paid after the hold expired / booking cancelled: the seats may
                        # already belong to someone else, so we do NOT resurrect the booking.
                        meta["needs_refund"] = True
                        logger.warning(
                            f"IPN: payment {payment.id} succeeded but booking "
                            f"{booking.id} is {booking.status}; flagged needs_refund"
                        )
                    await self._payment_repository.update(
                        payment.id,
                        session,
                        status=PaymentStatus.SUCCESS.value,
                        external_txn_id=transaction_no,
                        confirmed_at=now,
                        metadata=meta,
                    )
                else:
                    meta["failure_reason"] = f"VNPay response code: {response_code}"
                    await self._payment_repository.update(
                        payment.id,
                        session,
                        status=PaymentStatus.FAILED.value,
                        metadata=meta,
                    )
                    if booking.status == BookingStatus.CREATED:
                        await self._release(session, booking.id)

                await session.commit()
                return {"RspCode": "00", "Message": "Confirm Success"}

            except Exception as e:
                await session.rollback()
                logger.error(f"Error processing VNPay IPN callback: {e}")
                return {"RspCode": "99", "Message": "Unknown error"}

    async def _confirm(self, session, booking_id, transaction_no, now) -> None:
        await self._booking_repository.update(
            booking_id,
            session,
            status=BookingStatus.PAID.value,
            paid_at=now,
            payment_reference=transaction_no,
        )
        seats = await self._booking_seat_repository.get_booking_seats_by_booking_id(
            booking_id, session
        )
        for seat in seats:
            await self._booking_seat_repository.update(
                seat.id,
                session,
                purchased_at=now,
                ticket_code=seat.generate_ticket_code(),
            )

    async def _release(self, session, booking_id) -> None:
        """Payment failed: cancel the booking and free its seats."""
        await self._booking_repository.update(
            booking_id, session, status=BookingStatus.CANCELLED.value
        )
        seats = await self._booking_seat_repository.get_booking_seats_by_booking_id(
            booking_id, session
        )
        for seat in seats:
            await self._booking_seat_repository.update(seat.id, session, active=False)
