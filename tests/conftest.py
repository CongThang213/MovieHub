"""Test harness.

Uses a dedicated PostgreSQL + Redis (see docker-compose.test.yml), NEVER the dev
database: the suite refuses to run unless the database name ends with "_test".
Auth is the opt-in fake auth (Bearer fake:<uid>:<email>:<role>).
"""
import asyncio
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

import psycopg
import pytest
import pytest_asyncio

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

if sys.platform == "win32":  # psycopg async needs the selector loop on Windows
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

TEST_DB_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://moviehub:moviehub@127.0.0.1:55432/moviehub_test",
)
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "redis://127.0.0.1:56379/0")

if not urlparse(TEST_DB_URL).path.lstrip("/").endswith("_test"):
    raise RuntimeError(
        "Refusing to run tests: TEST_DATABASE_URL must point to a database whose "
        "name ends with '_test' (never the dev database)."
    )

# Set BEFORE the app (and its settings) is imported. Real env vars beat any .env.
os.environ.update(
    {
        "ENVIRONMENT": "test",
        "FAKE_AUTH_ENABLED": "true",
        "DATABASE_URL": TEST_DB_URL,
        "DATABASE_URL_ASYNC": TEST_DB_URL,
        "REDIS_URL": TEST_REDIS_URL,
        "PROJECT_NAME": "MovieHub-test",
        "PROJECT_VERSION": "test",
        "CLOUDINARY_CLOUD_NAME": "x",
        "CLOUDINARY_API_KEY": "x",
        "CLOUDINARY_API_SECRET": "x",
        "MAILERSEND_API_KEY": "x",
        "MAILERSEND_EMAIL": "test@example.com",
        "VNPAY_VERSION": "2.1.0",
        "VNPAY_TMNCODE": "x",
        "VNPAY_HASH_SECRET": "x",
        "VNPAY_PAYMENT_URL": "http://localhost/pay",
        "VNPAY_RETURN_URL": "http://localhost/return",
        "JWT_SECRET": "test-only-secret-0123456789-abcdefghijklmnop",
        "BCRYPT_ROUNDS": "4",  # fast hashing in tests only
        # generous limits so ordinary tests never trip them; rate-limit tests lower them
        "REGISTER_LIMIT": "1000",
        "LOGIN_LIMIT": "1000",
        "REFRESH_LIMIT": "1000",
        "BOOKING_HOLD_MINUTES": "15",
        "BOOKING_EXPIRY_SWEEP_SECONDS": "3600",  # tests drive expiry explicitly
    }
)

PG_DSN = TEST_DB_URL.replace("postgresql+psycopg://", "postgresql://")

from scripts.seed import (  # noqa: E402
    DEMO_ADMIN_EMAIL,
    DEMO_USER1_EMAIL,
    DEMO_USER2_EMAIL,
    DEV_ADMIN_PASSWORD,
    DEV_USER_PASSWORD,
    hash_password,
    user_id,
)

ADMIN_ID = user_id(DEMO_ADMIN_EMAIL)
USER1_ID = user_id(DEMO_USER1_EMAIL)
USER2_ID = user_id(DEMO_USER2_EMAIL)
LOAD_USERS = 20


async def login(client, email: str, password: str) -> dict:
    """Real login through POST /auth/login; returns Bearer headers."""
    r = await client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def sql(query: str, params=None):
    """Run SQL on the test DB (sync); returns rows for SELECT."""
    with psycopg.connect(PG_DSN, autocommit=True) as conn:
        cur = conn.execute(query, params)
        return cur.fetchall() if cur.description else None


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    """Create the schema from scratch with the real Alembic migrations."""
    sql("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT,
        check=True,
        env=os.environ.copy(),
    )


@pytest.fixture(autouse=True)
def fresh_data(migrated_database):
    """Empty every table and Redis, then load the demo seed + 30 extra customers."""
    import redis as _redis

    _redis.Redis.from_url(TEST_REDIS_URL).flushdb()
    tables = [
        r[0]
        for r in sql(
            "SELECT tablename FROM pg_tables WHERE schemaname='public' "
            "AND tablename <> 'alembic_version'"
        )
    ]
    sql("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " CASCADE")
    from scripts.seed import seed

    with psycopg.connect(PG_DSN) as conn:
        seed(conn)
        load_hash = hash_password(DEV_USER_PASSWORD)
        for i in range(1, LOAD_USERS + 1):
            conn.execute(
                "INSERT INTO users(id,email,name,account_type,created_at,password_hash) "
                "VALUES (%s,%s,%s,'CUSTOMER',now(),%s) ON CONFLICT DO NOTHING",
                (user_id(f"load-{i}@example.com"), f"load-{i}@example.com", f"Load {i}", load_hash),
            )
        conn.commit()
    yield


@pytest_asyncio.fixture(scope="session")
async def client(migrated_database):
    import httpx
    from src.main import app

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", timeout=60
        ) as c:
            yield c


@pytest_asyncio.fixture
async def admin(client, fresh_data):
    return await login(client, DEMO_ADMIN_EMAIL, DEV_ADMIN_PASSWORD)


@pytest_asyncio.fixture
async def user1(client, fresh_data):
    return await login(client, DEMO_USER1_EMAIL, DEV_USER_PASSWORD)


@pytest_asyncio.fixture
async def user2(client, fresh_data):
    return await login(client, DEMO_USER2_EMAIL, DEV_USER_PASSWORD)


@pytest_asyncio.fixture
async def load_users(client, fresh_data):
    """Headers for LOAD_USERS different customers, each logged in for real."""
    return [
        await login(client, f"load-{i}@example.com", DEV_USER_PASSWORD)
        for i in range(1, LOAD_USERS + 1)
    ]


@pytest.fixture
def redis_flush():
    import redis

    r = redis.Redis.from_url(TEST_REDIS_URL)
    r.flushdb()
    yield
    r.flushdb()
