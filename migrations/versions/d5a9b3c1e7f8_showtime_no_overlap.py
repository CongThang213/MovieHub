"""no overlapping showtimes in the same hall

The use case already checks for conflicts, but check-then-insert is racy:
concurrent requests can all pass the check (measured: 3 of 5 runs of 10 concurrent
requests created more than one overlapping showtime). The exclusion constraint makes
PostgreSQL the arbiter. Ranges are half-open [start, end), so back-to-back showtimes
(one ends exactly when the next starts) are allowed.

Fails (and rolls back) if overlapping showtimes already exist: fix the data first.
Requires the btree_gist extension (bundled with PostgreSQL contrib).

Revision ID: d5a9b3c1e7f8
Revises: c4e8a1d7f2b6
Create Date: 2026-12-21 20:00:00.000000

"""
from alembic import op


revision = "d5a9b3c1e7f8"
down_revision = "c4e8a1d7f2b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
    op.execute(
        "ALTER TABLE showtimes ADD CONSTRAINT ex_showtimes_no_overlap "
        "EXCLUDE USING gist (hall_id WITH =, tsrange(start_time, end_time) WITH &&)"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE showtimes DROP CONSTRAINT ex_showtimes_no_overlap")
