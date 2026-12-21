"""unique active seat per showtime

Adds booking_seats.active and a partial unique index so the same seat can never
be held by two active bookings for the same showtime (prevents double booking
even under concurrent requests). Cancelled/expired bookings release the seat by
setting active = false.

Revision ID: a1f3c9d2b7e4
Revises: 6a6366df244e
Create Date: 2026-12-21 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "a1f3c9d2b7e4"
down_revision = "6a6366df244e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "booking_seats",
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    # Seats of already-cancelled bookings no longer hold the seat
    op.execute(
        "UPDATE booking_seats SET active = false "
        "WHERE booking_id IN (SELECT id FROM bookings WHERE status = 'cancelled')"
    )
    # Fails loudly if existing data already contains duplicate active holds
    op.create_index(
        "uq_booking_seats_active_showtime_seat",
        "booking_seats",
        ["showtime_id", "seat_id"],
        unique=True,
        postgresql_where=sa.text("active"),
    )
    op.create_index("idx_bookings_status_created_at", "bookings", ["status", "created_at"])


def downgrade() -> None:
    op.drop_index("idx_bookings_status_created_at", table_name="bookings")
    op.drop_index("uq_booking_seats_active_showtime_seat", table_name="booking_seats")
    op.drop_column("booking_seats", "active")
