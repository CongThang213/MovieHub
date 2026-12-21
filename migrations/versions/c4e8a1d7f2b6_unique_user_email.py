"""unique user email (case-insensitive)

The original schema never created a unique constraint on users.email even though
the model declared one, so two accounts could share an email. Login and
registration treat emails case-insensitively, so the index is on lower(email).

Revision ID: c4e8a1d7f2b6
Revises: b7d2e5f1a9c3
Create Date: 2026-12-22 00:30:00.000000

"""
from alembic import op


revision = "c4e8a1d7f2b6"
down_revision = "b7d2e5f1a9c3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Fails loudly (and rolls back) if duplicate emails already exist: resolve them first.
    op.execute("CREATE UNIQUE INDEX uq_users_email_lower ON users (lower(email))")


def downgrade() -> None:
    op.drop_index("uq_users_email_lower", table_name="users")
