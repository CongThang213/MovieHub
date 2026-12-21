"""Unit tests for the building blocks of authentication (no HTTP involved)."""
import asyncio
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from starlette.requests import Request

from config.auth_config import AuthSettings
from src.application.exceptions.auth_exceptions import (
    AuthenticationError,
    RateLimitExceededError,
    TokenExpiredError,
)
from src.infrastructure.security.client_ip import client_ip, parse_trusted_proxies
from src.infrastructure.security.password_hasher import PasswordHasher
from src.infrastructure.security.rate_limiter import (
    LoginAttemptTracker,
    RateLimiter,
    slowdown_seconds,
)
from src.infrastructure.security.token_service import ACCESS, REFRESH, TokenService
from src.infrastructure.security.token_store import TokenStore
from src.infrastructure.services.redis_service import RedisService
from tests.conftest import TEST_REDIS_URL

SECRET = "unit-test-secret-0123456789-abcdefghijklmnop"


def settings(**kw) -> AuthSettings:
    return AuthSettings(_env_file=None, jwt_secret=SECRET, **kw)


# --- password hashing --------------------------------------------------------
async def test_hash_and_verify():
    h = PasswordHasher(rounds=4)
    hashed = await h.hash("Str0ng!pass")
    assert hashed != "Str0ng!pass" and hashed.startswith("$2")
    assert await h.verify("Str0ng!pass", hashed)
    assert not await h.verify("wrong", hashed)


async def test_same_password_gets_different_salts():
    h = PasswordHasher(rounds=4)
    assert await h.hash("Str0ng!pass") != await h.hash("Str0ng!pass")


async def test_locked_or_malformed_hash_never_verifies():
    h = PasswordHasher(rounds=4)
    assert not await h.verify("anything", "!")
    assert not await h.verify("anything", "not-a-hash")


async def test_passwords_over_72_bytes_are_rejected():
    h = PasswordHasher(rounds=4)
    with pytest.raises(ValueError):
        await h.hash("a" * 73)
    assert not await h.verify("a" * 73, await h.hash("a" * 72))


# --- JWT ----------------------------------------------------------------------
def test_token_roundtrip_and_fields():
    svc = TokenService(settings())
    pair = svc.issue_pair("user-1")
    a = svc.decode(pair.access_token, ACCESS)
    r = svc.decode(pair.refresh_token, REFRESH)
    assert a.sub == r.sub == "user-1"
    assert a.jti != r.jti and a.fid == r.fid
    assert a.exp - a.iat == timedelta(minutes=15)
    assert r.exp - r.iat == timedelta(days=7)
    assert pair.access_expires_in == 900
    assert "role" not in jwt.decode(pair.access_token, options={"verify_signature": False})


def test_every_token_has_its_own_jti_and_new_login_new_family():
    svc = TokenService(settings())
    p1, p2 = svc.issue_pair("u"), svc.issue_pair("u")
    assert len({p1.access.jti, p1.refresh.jti, p2.access.jti, p2.refresh.jti}) == 4
    assert p1.access.fid != p2.access.fid
    assert svc.issue_pair("u", family_id=p1.access.fid).access.fid == p1.access.fid


def test_expired_token_is_rejected():
    svc = TokenService(settings(access_token_minutes=-1))
    with pytest.raises(TokenExpiredError):
        svc.decode(svc.issue_pair("u").access_token, ACCESS)


def test_token_type_cannot_be_swapped():
    svc = TokenService(settings())
    pair = svc.issue_pair("u")
    with pytest.raises(AuthenticationError):
        svc.decode(pair.refresh_token, ACCESS)
    with pytest.raises(AuthenticationError):
        svc.decode(pair.access_token, REFRESH)


def test_tampered_or_foreign_tokens_are_rejected():
    svc = TokenService(settings())
    good = svc.issue_pair("u").access_token
    other = TokenService(AuthSettings(_env_file=None, jwt_secret="x" * 40))
    with pytest.raises(AuthenticationError):
        svc.decode(other.issue_pair("u").access_token, ACCESS)  # wrong secret
    with pytest.raises(AuthenticationError):
        svc.decode(good[:-3] + "abc", ACCESS)  # broken signature
    with pytest.raises(AuthenticationError):
        svc.decode("garbage", ACCESS)


def test_alg_none_token_is_rejected():
    now = int(datetime.now(timezone.utc).timestamp())
    forged = jwt.encode(
        {"sub": "admin", "jti": "j", "fid": "f", "type": "access", "iat": now, "exp": now + 600},
        key="",
        algorithm="none",
    )
    with pytest.raises(AuthenticationError):
        TokenService(settings()).decode(forged, ACCESS)


def test_token_missing_required_claims_is_rejected():
    now = int(datetime.now(timezone.utc).timestamp())
    no_jti = jwt.encode(
        {"sub": "u", "fid": "f", "type": "access", "iat": now, "exp": now + 600},
        SECRET,
        algorithm="HS256",
    )
    with pytest.raises(AuthenticationError):
        TokenService(settings()).decode(no_jti, ACCESS)


# --- production safety of the secret -----------------------------------------
def test_blank_secret_falls_back_to_the_insecure_dev_default():
    s = AuthSettings(_env_file=None, jwt_secret="  ")
    assert s.jwt_secret == "dev-insecure-change-me"
    with pytest.raises(RuntimeError):
        s.validate_for_production()


@pytest.mark.parametrize("secret", ["", "secret", "changeme", "dev-insecure-change-me", "short"])
def test_production_rejects_missing_default_or_short_secret(secret):
    with pytest.raises(RuntimeError):
        AuthSettings(_env_file=None, jwt_secret=secret).validate_for_production()


def test_production_accepts_a_long_random_secret():
    AuthSettings(_env_file=None, jwt_secret="k" * 48).validate_for_production()


# --- client IP behind a reverse proxy ----------------------------------------
def make_request(peer: str, xff: str | None = None) -> Request:
    headers = [(b"x-forwarded-for", xff.encode())] if xff is not None else []
    return Request(
        {"type": "http", "headers": headers, "client": (peer, 1234), "method": "GET", "path": "/"}
    )


TRUSTED = parse_trusted_proxies("10.0.0.0/8, 127.0.0.1")


def test_forwarded_header_ignored_without_trusted_proxy():
    assert client_ip(make_request("203.0.113.5", "1.2.3.4"), []) == "203.0.113.5"


def test_forwarded_header_ignored_when_peer_is_not_a_trusted_proxy():
    assert client_ip(make_request("203.0.113.5", "1.2.3.4"), TRUSTED) == "203.0.113.5"


def test_forwarded_header_used_when_peer_is_trusted():
    assert client_ip(make_request("10.1.1.1", "198.51.100.7"), TRUSTED) == "198.51.100.7"


def test_spoofed_left_entries_are_ignored():
    # client sent "1.1.1.1"; our proxy appended the real address
    req = make_request("10.1.1.1", "1.1.1.1, 198.51.100.7")
    assert client_ip(req, TRUSTED) == "198.51.100.7"


def test_chain_of_trusted_proxies_is_skipped():
    req = make_request("10.1.1.1", "198.51.100.7, 10.2.2.2")
    assert client_ip(req, TRUSTED) == "198.51.100.7"


def test_garbage_forwarded_header_falls_back_to_peer():
    assert client_ip(make_request("10.1.1.1", "not-an-ip"), TRUSTED) == "10.1.1.1"


def test_trusted_proxy_without_header_uses_peer():
    assert client_ip(make_request("10.1.1.1"), TRUSTED) == "10.1.1.1"


# --- login slowdown ------------------------------------------------------------
def test_slowdown_grows_but_is_capped_and_never_blocks():
    assert [slowdown_seconds(n) for n in (0, 1, 3)] == [0.0, 0.0, 0.0]
    assert slowdown_seconds(4) == 0.25 < slowdown_seconds(5) < slowdown_seconds(6)
    assert slowdown_seconds(50) == 2.0  # capped: a delay, not a lockout


# --- Redis-backed pieces -------------------------------------------------------
@pytest.fixture
async def redis_service(redis_flush):
    svc = RedisService(TEST_REDIS_URL)
    await svc.connect()
    yield svc
    await svc.disconnect()


async def test_rate_limiter_allows_up_to_limit_then_blocks(redis_service):
    rl = RateLimiter(redis_service)
    results = [await rl.hit("login", "1.1.1.1", limit=3, window=60) for _ in range(5)]
    assert [r.allowed for r in results] == [True, True, True, False, False]
    assert results[-1].count == 5 and 0 < results[-1].retry_after <= 60
    with pytest.raises(RateLimitExceededError) as exc:
        await rl.enforce("login", "1.1.1.1", limit=3, window=60)
    assert exc.value.status_code == 429 and exc.value.details["retry_after"] > 0


async def test_rate_limiter_is_per_identifier_and_per_scope(redis_service):
    rl = RateLimiter(redis_service)
    for _ in range(3):
        await rl.hit("login", "1.1.1.1", limit=3, window=60)
    assert not (await rl.hit("login", "1.1.1.1", 3, 60)).allowed
    assert (await rl.hit("login", "2.2.2.2", 3, 60)).allowed
    assert (await rl.hit("register", "1.1.1.1", 3, 60)).allowed


async def test_rate_limiter_window_resets(redis_service):
    rl = RateLimiter(redis_service)
    assert (await rl.hit("x", "a", 1, 1)).allowed
    assert not (await rl.hit("x", "a", 1, 1)).allowed
    await asyncio.sleep(1.2)
    assert (await rl.hit("x", "a", 1, 1)).allowed


async def test_login_attempt_tracker_counts_and_resets(redis_service):
    t = LoginAttemptTracker(redis_service)
    assert await t.failures("a@x.com") == 0
    for _ in range(4):
        await t.record_failure("a@x.com")
    assert await t.failures("a@x.com") == 4
    assert await t.failures("b@x.com") == 0
    await t.reset("a@x.com")
    assert await t.failures("a@x.com") == 0


async def test_token_store_refresh_can_be_consumed_only_once(redis_service):
    store = TokenStore(redis_service)
    assert await store.consume_refresh("jti-1", 60) is True
    assert await store.consume_refresh("jti-1", 60) is False


async def test_token_store_revocation(redis_service):
    store = TokenStore(redis_service)
    assert not await store.is_revoked("j1", "f1")
    await store.revoke_token("j1", 60)
    assert await store.is_revoked("j1", "f1") and not await store.is_revoked("j2", "f1")
    await store.revoke_family("f2", 60)
    assert await store.is_revoked("anything", "f2") and await store.is_family_revoked("f2")


async def test_revocation_entries_expire_with_the_token(redis_service):
    store = TokenStore(redis_service)
    await store.revoke_token("short", 1)
    assert await store.is_revoked("short", "f")
    await asyncio.sleep(1.3)
    assert not await store.is_revoked("short", "f")
