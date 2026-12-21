"""users: password_hash, is_active, server-generated UUID ids

Prepares the users table for self-hosted JWT authentication:
  * password_hash (bcrypt) and is_active columns
  * every user id becomes a UUID; all foreign keys that reference users.id
    (bookings.user_id, film_reviews.author_id, ...) and the polymorphic
    images.owner_id are rewritten consistently.

Existing users (they came from an external identity provider) get the locked
hash '!' and cannot log in until they are re-created or given a password.

Revision ID: b7d2e5f1a9c3
Revises: a1f3c9d2b7e4
Create Date: 2026-12-22 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "b7d2e5f1a9c3"
down_revision = "a1f3c9d2b7e4"
branch_labels = None
depends_on = None

UUID_RE = "^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"


def _fks_to_users(bind):
    insp = sa.inspect(bind)
    found = []
    for table in insp.get_table_names():
        for fk in insp.get_foreign_keys(table):
            if fk["referred_table"] == "users" and fk["referred_columns"] == ["id"]:
                found.append((table, fk["name"], fk["constrained_columns"]))
    return found


def _recreate_fks(fks, onupdate):
    for table, name, cols in fks:
        op.drop_constraint(name, table, type_="foreignkey")
        op.create_foreign_key(name, table, "users", cols, ["id"], onupdate=onupdate)


def upgrade() -> None:
    bind = op.get_bind()

    op.add_column("users", sa.Column("password_hash", sa.String(255), nullable=True))
    op.execute("UPDATE users SET password_hash = '!' WHERE password_hash IS NULL")
    op.alter_column("users", "password_hash", nullable=False)
    op.add_column(
        "users",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
    )

    # Rewrite non-UUID ids to UUIDs, cascading into every referencing column.
    fks = _fks_to_users(bind)
    op.execute(
        "CREATE TEMP TABLE _user_id_map ON COMMIT DROP AS "
        "SELECT id AS old_id, gen_random_uuid()::text AS new_id FROM users "
        f"WHERE id !~* '{UUID_RE}'"
    )
    # images.owner_id has no foreign key (polymorphic owner): update it by hand
    op.execute(
        "UPDATE images SET owner_id = m.new_id FROM _user_id_map m "
        "WHERE images.owner_id = m.old_id"
    )
    _recreate_fks(fks, onupdate="CASCADE")
    op.execute(
        "UPDATE users SET id = m.new_id FROM _user_id_map m WHERE users.id = m.old_id"
    )
    _recreate_fks(fks, onupdate=None)


def downgrade() -> None:
    # User ids stay UUIDs: the original external ids are not recoverable.
    op.drop_column("users", "is_active")
    op.drop_column("users", "password_hash")
