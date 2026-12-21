"""unique film format name

The model declared film_formats.name unique but the original migration never created
the constraint, so duplicate formats could be inserted. Creates the unique index under
the name the model uses (ix_film_formats_name).

Fails (and rolls back) if duplicate names already exist: merge them first.

Revision ID: e8c2f4a6b1d3
Revises: d5a9b3c1e7f8
Create Date: 2026-12-21 21:00:00.000000

"""
from alembic import op


revision = "e8c2f4a6b1d3"
down_revision = "d5a9b3c1e7f8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_film_formats_name", "film_formats", ["name"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_film_formats_name", table_name="film_formats")
