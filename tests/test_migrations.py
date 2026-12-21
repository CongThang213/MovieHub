"""Alembic migrations on throwaway databases (never the shared test database).

Covers both paths: a brand-new database, and a database that already holds data
in the old schema (users keyed by external ids) which must be upgraded in place.
"""
import os
import re
import subprocess
import sys
import uuid

import psycopg
import pytest

from tests.conftest import PG_DSN, ROOT, TEST_DB_URL

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
OLD_HEAD = "a1f3c9d2b7e4"  # last revision before password_hash / UUID ids


def _admin_dsn() -> str:
    return PG_DSN.rsplit("/", 1)[0] + "/postgres"


@pytest.fixture
def scratch_db():
    name = f"mig_{uuid.uuid4().hex[:8]}_test"
    with psycopg.connect(_admin_dsn(), autocommit=True) as c:
        c.execute(f'CREATE DATABASE "{name}"')
    dsn = PG_DSN.rsplit("/", 1)[0] + f"/{name}"
    url = TEST_DB_URL.rsplit("/", 1)[0] + f"/{name}"
    yield dsn, url
    with psycopg.connect(_admin_dsn(), autocommit=True) as c:
        c.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _alembic(url: str, *args: str):
    env = {**os.environ, "DATABASE_URL": url, "DATABASE_URL_ASYNC": url}
    subprocess.run(
        [sys.executable, "-m", "alembic", *args], cwd=ROOT, env=env, check=True
    )


def test_fresh_database_upgrades_to_head(scratch_db):
    dsn, url = scratch_db
    _alembic(url, "upgrade", "head")
    with psycopg.connect(dsn) as c:
        cols = {
            r[0]: (r[1], r[2])
            for r in c.execute(
                "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
                "WHERE table_name='users'"
            )
        }
        assert cols["password_hash"] == ("character varying", "NO")
        assert cols["is_active"] == ("boolean", "NO")
        n_tables = c.execute(
            "SELECT count(*) FROM pg_tables WHERE schemaname='public' "
            "AND tablename <> 'alembic_version'"
        ).fetchone()[0]
        assert n_tables == 26
        # emails are unique case-insensitively
        assert c.execute(
            "SELECT indexdef FROM pg_indexes WHERE indexname='uq_users_email_lower'"
        ).fetchone()
        # the partial unique index from the double-booking fix is present
        assert c.execute(
            "SELECT indexdef FROM pg_indexes WHERE indexname='uq_booking_seats_active_showtime_seat'"
        ).fetchone()


def test_upgrade_rewrites_user_ids_and_foreign_keys_on_old_schema(scratch_db):
    dsn, url = scratch_db
    _alembic(url, "upgrade", OLD_HEAD)
    with psycopg.connect(dsn) as c:
        c.execute(
            "INSERT INTO users(id,email,name,account_type,created_at) VALUES "
            "('fbuid-AAA','a@x.com','A','CUSTOMER',now()),"
            "('fbuid-BBB','b@x.com','B','ADMIN',now())"
        )
        c.execute("INSERT INTO cities(id,name,country) VALUES ('c','C','VN')")
        c.execute(
            "INSERT INTO films(id,title,votes,rating) VALUES ('f1','F',0,0)"
        )
        c.execute(
            "INSERT INTO bookings(id,user_id,status,created_at) VALUES "
            "('bk1','fbuid-AAA','created',now()),('bk2','fbuid-BBB','paid',now())"
        )
        c.execute(
            "INSERT INTO film_reviews(id,film_id,author_id,rating,created_at) "
            "VALUES ('r1','f1','fbuid-AAA',5,now())"
        )
        c.execute(
            "INSERT INTO images(id,owner_id,type,public_id,is_temp,created_at) "
            "VALUES ('i1','fbuid-AAA','AVATAR','p1',false,now())"
        )
        c.commit()

    _alembic(url, "upgrade", "head")

    with psycopg.connect(dsn) as c:
        users = dict(c.execute("SELECT email, id FROM users").fetchall())
        assert all(UUID_RE.match(i) for i in users.values())
        assert users["a@x.com"] != users["b@x.com"]
        # every reference followed its user, nothing was orphaned
        book = dict(c.execute("SELECT id, user_id FROM bookings").fetchall())
        assert book == {"bk1": users["a@x.com"], "bk2": users["b@x.com"]}
        assert c.execute("SELECT author_id FROM film_reviews").fetchone()[0] == users["a@x.com"]
        assert c.execute("SELECT owner_id FROM images").fetchone()[0] == users["a@x.com"]
        # old users get a locked (unusable) password hash and stay active
        row = c.execute("SELECT password_hash, is_active FROM users LIMIT 1").fetchone()
        assert row == ("!", True)
        # foreign keys are back to their original (non-cascading) form
        fks = c.execute(
            "SELECT conname, confupdtype FROM pg_constraint "
            "WHERE contype='f' AND confrelid='users'::regclass"
        ).fetchall()
        assert {n for n, _ in fks} == {"bookings_user_id_fkey", "film_reviews_author_id_fkey"}
        assert all(t == "a" for _, t in fks)  # 'a' = NO ACTION
        # referential integrity still enforced
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            c.execute(
                "INSERT INTO bookings(id,user_id,status,created_at) "
                "VALUES ('bad','nobody','created',now())"
            )
