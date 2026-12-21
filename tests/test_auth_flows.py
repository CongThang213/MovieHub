"""End-to-end authentication tests: real register / login / refresh / logout over HTTP."""
import asyncio
import json
import os
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

import jwt
import pytest

from scripts.seed import DEV_ADMIN_PASSWORD, DEV_USER_PASSWORD, resolve_passwords
from tests.conftest import (
    ROOT,
    USER1_ID,
    DEMO_USER1_EMAIL,
    login,
    sql,
)

STRONG = "Str0ng!pass1"


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


async def do_login(client, email=DEMO_USER1_EMAIL, password=DEV_USER_PASSWORD):
    r = await client.post("/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r.json()


def register_payload(email="new@example.com", password=STRONG, **user_extra):
    return {"user": {"name": "New User", "email": email, "password": password, **user_extra}}


def forge(sub, *, minutes=15, typ="access", secret=None, **extra):
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": sub,
            "jti": "forged-jti",
            "fid": "forged-fid",
            "type": typ,
            "iat": int((now - timedelta(minutes=30)).timestamp()),
            "exp": int((now + timedelta(minutes=minutes)).timestamp()),
            **extra,
        },
        secret or os.environ["JWT_SECRET"],
        algorithm="HS256",
    )


# --- registration --------------------------------------------------------------
async def test_register_creates_customer_and_can_log_in(client):
    r = await client.post("/auth/register", json=register_payload("New@Example.COM"))
    assert r.status_code == 201
    user = r.json()["user"]
    assert user["email"] == "new@example.com" and user["account_type"] == "customer"
    assert "password" not in json.dumps(r.json()).lower()
    tokens = await do_login(client, "new@example.com", STRONG)
    me = await client.get("/auth/me", headers=bearer(tokens["access_token"]))
    assert me.status_code == 200 and me.json()["user"]["id"] == user["id"]


async def test_password_is_stored_as_bcrypt_hash(client):
    await client.post("/auth/register", json=register_payload())
    stored = sql("SELECT password_hash FROM users WHERE email='new@example.com'")[0][0]
    assert stored.startswith("$2") and STRONG not in stored


async def test_client_cannot_choose_role_at_registration(client):
    r = await client.post(
        "/auth/register", json=register_payload(account_type="admin", is_active=False)
    )
    assert r.status_code == 201 and r.json()["user"]["account_type"] == "customer"
    row = sql("SELECT account_type, is_active FROM users WHERE email='new@example.com'")[0]
    assert row == ("CUSTOMER", True)


async def test_duplicate_email_is_rejected_case_insensitively(client):
    assert (await client.post("/auth/register", json=register_payload())).status_code == 201
    r = await client.post("/auth/register", json=register_payload("NEW@example.com"))
    assert r.status_code == 409 and r.json()["error_code"] == "USER_ALREADY_EXISTS"


async def test_concurrent_registrations_with_one_email_create_one_account(client):
    results = await asyncio.gather(
        *[client.post("/auth/register", json=register_payload("race@example.com")) for _ in range(10)]
    )
    assert Counter(r.status_code for r in results) == {201: 1, 409: 9}
    assert sql("SELECT count(*) FROM users WHERE email='race@example.com'")[0][0] == 1


@pytest.mark.parametrize(
    "password",
    ["Sh0rt!a", "alllowercase1!", "NoDigits!here", "NoSpecial123abc", "a" * 40 + "A1!" + "é" * 20],
)
async def test_weak_or_oversized_passwords_are_rejected(client, password):
    r = await client.post("/auth/register", json=register_payload(password=password))
    assert r.status_code == 422, r.text


async def test_password_minimum_length_is_enforced(client):
    r = await client.post("/auth/register", json=register_payload(password="Ab1!xyz"))  # 7 chars
    assert r.status_code == 422
    ok = await client.post("/auth/register", json=register_payload(password="Ab1!xyzq"))  # 8
    assert ok.status_code == 201


async def test_password_with_spaces_is_not_trimmed(client):
    pw = "  Str0ng!pass1  "
    await client.post("/auth/register", json=register_payload(password=pw))
    assert (await client.post("/auth/login", json={"email": "new@example.com", "password": pw})).status_code == 200
    r = await client.post("/auth/login", json={"email": "new@example.com", "password": pw.strip()})
    assert r.status_code == 401


# --- login ---------------------------------------------------------------------
async def test_login_returns_tokens(client):
    t = await do_login(client)
    assert t["token_type"] == "bearer" and t["expires_in"] == 900
    assert t["access_token"] != t["refresh_token"]


async def test_wrong_password_and_unknown_email_are_indistinguishable(client):
    wrong = await client.post("/auth/login", json={"email": DEMO_USER1_EMAIL, "password": "Wrong!pass1"})
    unknown = await client.post("/auth/login", json={"email": "nobody@example.com", "password": "Wrong!pass1"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert wrong.json()["error_code"] == "INVALID_CREDENTIALS"


async def test_disabled_account_gets_the_same_generic_error(client):
    sql("UPDATE users SET is_active=false WHERE email=%s", (DEMO_USER1_EMAIL,))
    r = await client.post("/auth/login", json={"email": DEMO_USER1_EMAIL, "password": DEV_USER_PASSWORD})
    assert r.status_code == 401 and r.json()["error_code"] == "INVALID_CREDENTIALS"


async def test_login_email_is_case_insensitive(client):
    assert (await client.post("/auth/login", json={"email": DEMO_USER1_EMAIL.upper(), "password": DEV_USER_PASSWORD})).status_code == 200


async def test_users_migrated_from_the_old_system_cannot_log_in(client):
    sql("UPDATE users SET password_hash='!' WHERE email=%s", (DEMO_USER1_EMAIL,))
    r = await client.post("/auth/login", json={"email": DEMO_USER1_EMAIL, "password": "!"})
    assert r.status_code == 401


# --- using access tokens ---------------------------------------------------------
async def test_missing_malformed_and_foreign_tokens_are_rejected(client, user1):
    assert (await client.get("/auth/me")).status_code == 401
    assert (await client.get("/auth/me", headers={"Authorization": "Token abc"})).status_code == 401
    assert (await client.get("/auth/me", headers=bearer("garbage"))).status_code == 401
    other_secret = forge(USER1_ID, secret="a-completely-different-secret-0123456789")
    assert (await client.get("/auth/me", headers=bearer(other_secret))).status_code == 401
    assert (await client.get("/auth/me", headers=user1)).status_code == 200


async def test_expired_access_token_is_rejected(client):
    r = await client.get("/auth/me", headers=bearer(forge(USER1_ID, minutes=-1)))
    assert r.status_code == 401 and r.json()["error_code"] == "TOKEN_EXPIRED"


async def test_refresh_token_cannot_be_used_as_access_token(client):
    t = await do_login(client)
    assert (await client.get("/auth/me", headers=bearer(t["refresh_token"]))).status_code == 401


async def test_token_for_deleted_user_is_rejected(client):
    t = await do_login(client)
    sql("UPDATE users SET is_active=false WHERE email=%s", (DEMO_USER1_EMAIL,))
    assert (await client.get("/auth/me", headers=bearer(t["access_token"]))).status_code == 401


async def test_role_comes_from_the_database_not_the_token(client, user1):
    # a validly signed token that *claims* to be admin is still just a customer
    claims_admin = forge(USER1_ID, account_type="admin", role="admin")
    assert (await client.post("/genres/", json={"name": "x"}, headers=bearer(claims_admin))).status_code == 403
    # ...and promoting the user in the DB takes effect on the very same token
    sql("UPDATE users SET account_type='ADMIN' WHERE email=%s", (DEMO_USER1_EMAIL,))
    assert (await client.post("/genres/", json={"name": "x"}, headers=user1)).status_code == 201


async def test_unmapped_paths_are_denied_to_customers(client, user1, admin):
    assert (await client.get("/not-declared-anywhere", headers=user1)).status_code == 403
    assert (await client.get("/not-declared-anywhere", headers=admin)).status_code == 404


# --- refresh token rotation -------------------------------------------------------
async def test_refresh_returns_a_new_working_pair(client):
    t = await do_login(client)
    r = await client.post("/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert r.status_code == 200
    new = r.json()
    assert new["access_token"] != t["access_token"] and new["refresh_token"] != t["refresh_token"]
    assert (await client.get("/auth/me", headers=bearer(new["access_token"]))).status_code == 200


async def test_used_refresh_token_is_rejected_when_replayed(client):
    t = await do_login(client)
    first = await client.post("/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert first.status_code == 200
    replay = await client.post("/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert replay.status_code == 401


async def test_replaying_a_used_refresh_token_revokes_the_whole_session(client):
    t = await do_login(client)
    new = (await client.post("/auth/refresh", json={"refresh_token": t["refresh_token"]})).json()
    await client.post("/auth/refresh", json={"refresh_token": t["refresh_token"]})  # replay: attack detected
    # the legitimate newest tokens of that login are dead too
    assert (await client.post("/auth/refresh", json={"refresh_token": new["refresh_token"]})).status_code == 401
    assert (await client.get("/auth/me", headers=bearer(new["access_token"]))).status_code == 401
    # a different login (another device) is untouched
    other = await do_login(client)
    assert (await client.get("/auth/me", headers=bearer(other["access_token"]))).status_code == 200


async def test_only_one_of_many_concurrent_refreshes_succeeds(client):
    t = await do_login(client)
    results = await asyncio.gather(
        *[client.post("/auth/refresh", json={"refresh_token": t["refresh_token"]}) for _ in range(8)]
    )
    codes = Counter(r.status_code for r in results)
    assert codes[200] == 1 and codes[401] == 7


async def test_access_token_cannot_be_used_to_refresh(client):
    t = await do_login(client)
    assert (await client.post("/auth/refresh", json={"refresh_token": t["access_token"]})).status_code == 401


async def test_expired_refresh_token_is_rejected(client):
    r = await client.post("/auth/refresh", json={"refresh_token": forge(USER1_ID, typ="refresh", minutes=-1)})
    assert r.status_code == 401


# --- logout -----------------------------------------------------------------------
async def test_access_token_is_rejected_after_logout(client):
    t = await do_login(client)
    h = bearer(t["access_token"])
    assert (await client.get("/auth/me", headers=h)).status_code == 200
    assert (await client.post("/auth/logout", headers=h)).status_code == 200
    assert (await client.get("/auth/me", headers=h)).status_code == 401
    assert (await client.post("/auth/logout", headers=h)).status_code == 401  # already out


async def test_logout_also_kills_the_refresh_token(client):
    t = await do_login(client)
    await client.post("/auth/logout", headers=bearer(t["access_token"]))
    assert (await client.post("/auth/refresh", json={"refresh_token": t["refresh_token"]})).status_code == 401


async def test_logout_only_ends_the_current_session(client):
    a, b = await do_login(client), await do_login(client)
    await client.post("/auth/logout", headers=bearer(a["access_token"]))
    assert (await client.get("/auth/me", headers=bearer(b["access_token"]))).status_code == 200
    assert (await client.post("/auth/refresh", json={"refresh_token": b["refresh_token"]})).status_code == 200


async def test_logout_requires_authentication(client):
    assert (await client.post("/auth/logout")).status_code == 401


# --- rate limiting (HTTP level) -----------------------------------------------------
@pytest.fixture
def auth_settings(monkeypatch):
    from src.main import container

    return container.config().auth, monkeypatch


async def test_login_is_rate_limited_per_ip(client, auth_settings):
    cfg, mp = auth_settings
    mp.setattr(cfg, "login_limit", 3)
    body = {"email": "nobody@example.com", "password": "x"}
    codes = [(await client.post("/auth/login", json=body)).status_code for _ in range(5)]
    assert codes == [401, 401, 401, 429, 429]
    blocked = await client.post("/auth/login", json=body)
    assert blocked.json()["error_code"] == "RATE_LIMIT_EXCEEDED"
    assert 0 < int(blocked.headers["Retry-After"]) <= 60


async def test_register_and_refresh_are_rate_limited(client, auth_settings):
    cfg, mp = auth_settings
    mp.setattr(cfg, "register_limit", 2)
    mp.setattr(cfg, "refresh_limit", 2)
    reg = [(await client.post("/auth/register", json=register_payload(f"u{i}@example.com"))).status_code for i in range(3)]
    assert reg == [201, 201, 429]
    ref = [(await client.post("/auth/refresh", json={"refresh_token": "x"})).status_code for _ in range(3)]
    assert ref == [401, 401, 429]


async def test_forwarded_header_is_ignored_unless_proxy_is_trusted(client, auth_settings):
    cfg, mp = auth_settings
    mp.setattr(cfg, "login_limit", 2)
    mp.setattr(cfg, "trusted_proxies", "")
    body = {"email": "nobody@example.com", "password": "x"}
    codes = [
        (await client.post("/auth/login", json=body, headers={"X-Forwarded-For": f"10.0.0.{i}"})).status_code
        for i in range(4)
    ]
    assert codes == [401, 401, 429, 429]  # changing the header does not dodge the limit


async def test_behind_a_trusted_proxy_each_real_client_has_its_own_limit(client, auth_settings):
    cfg, mp = auth_settings
    mp.setattr(cfg, "login_limit", 2)
    mp.setattr(cfg, "trusted_proxies", "127.0.0.1")  # the test client connects from 127.0.0.1
    body = {"email": "nobody@example.com", "password": "x"}

    async def attempt(real_ip, spoof=""):
        xff = f"{spoof}, {real_ip}" if spoof else real_ip
        return (await client.post("/auth/login", json=body, headers={"X-Forwarded-For": xff})).status_code

    assert [await attempt("203.0.113.1") for _ in range(3)] == [401, 401, 429]
    assert await attempt("203.0.113.2") == 401  # a different client is not affected
    # spoofing extra entries on the left does not give a fresh counter
    assert await attempt("203.0.113.1", spoof="1.1.1.1") == 429


async def test_failed_logins_slow_down_but_never_lock_the_account(client, monkeypatch):
    import src.application.use_cases.authentication.login_use_case as login_module

    delays = []

    async def fake_sleep(seconds):
        delays.append(seconds)

    monkeypatch.setattr(login_module, "asyncio", type("A", (), {"sleep": staticmethod(fake_sleep)}))
    for _ in range(7):
        r = await client.post("/auth/login", json={"email": DEMO_USER1_EMAIL, "password": "Wrong!pass1"})
        assert r.status_code == 401
    assert delays and delays == sorted(delays) and max(delays) > 0
    # the real owner can still log in, and that clears the penalty
    assert (await client.post("/auth/login", json={"email": DEMO_USER1_EMAIL, "password": DEV_USER_PASSWORD})).status_code == 200
    delays.clear()
    await client.post("/auth/login", json={"email": DEMO_USER1_EMAIL, "password": "Wrong!pass1"})
    assert delays == []


# --- WebSocket authentication ----------------------------------------------------------
async def ws_connect(path: str, first_message: dict | None):
    """Drive the ASGI app's WebSocket endpoint in-process; returns the events it sent."""
    from src.main import app

    inbox: asyncio.Queue = asyncio.Queue()
    sent: list = []

    async def receive():
        return await inbox.get()

    async def send(message):
        sent.append(message)

    scope = {
        "type": "websocket",
        "asgi": {"version": "3.0"},
        "scheme": "ws",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": [],
        "client": ("127.0.0.1", 5000),
        "server": ("test", 80),
        "subprotocols": [],
    }
    await inbox.put({"type": "websocket.connect"})
    if first_message is not None:
        await inbox.put({"type": "websocket.receive", "text": json.dumps(first_message)})
    task = asyncio.create_task(app(scope, receive, send))
    await asyncio.sleep(0.6)
    await inbox.put({"type": "websocket.disconnect", "code": 1000})
    await asyncio.wait_for(task, 5)
    return sent


async def test_websocket_accepts_a_valid_token_sent_in_the_first_message(client, redis_flush):
    t = await do_login(client)
    sent = await ws_connect("/ws/seat-booking/show-1", {"action": "auth", "token": t["access_token"]})
    kinds = [m["type"] for m in sent]
    assert "websocket.accept" in kinds
    assert not any(m["type"] == "websocket.close" and m.get("code") == 1008 for m in sent)


@pytest.mark.parametrize(
    "first",
    [{"action": "reserve", "seat_id": "x"}, {"action": "auth", "token": "garbage"}, {"action": "auth"}],
)
async def test_websocket_rejects_missing_or_invalid_credentials(client, redis_flush, first):
    sent = await ws_connect("/ws/seat-booking/show-1", first)
    assert any(m["type"] == "websocket.close" and m.get("code") == 1008 for m in sent)


async def test_websocket_rejects_a_revoked_token(client, redis_flush):
    t = await do_login(client)
    await client.post("/auth/logout", headers=bearer(t["access_token"]))
    sent = await ws_connect("/ws/seat-booking/show-1", {"action": "auth", "token": t["access_token"]})
    assert any(m["type"] == "websocket.close" and m.get("code") == 1008 for m in sent)


# --- startup / seed safety in production -------------------------------------------------
def _import_app(env_overrides: dict, drop: tuple = ()):
    env = {**os.environ, **env_overrides}
    for key in drop:
        env.pop(key, None)
    return subprocess.run(
        [sys.executable, "-W", "ignore", "-c", "import src.main"],
        cwd=ROOT, env=env, capture_output=True, text=True,
    )


@pytest.mark.parametrize("secret", [None, "", "dev-insecure-change-me", "short-secret"])
def test_app_refuses_to_start_in_production_with_a_bad_jwt_secret(secret):
    overrides = {"ENVIRONMENT": "production"}
    drop = ("JWT_SECRET",)
    if secret is not None:
        overrides["JWT_SECRET"] = secret
    proc = _import_app(overrides, drop=drop if secret is None else ())
    assert proc.returncode != 0 and "JWT_SECRET" in proc.stderr


def test_app_starts_in_production_with_a_strong_secret():
    proc = _import_app({"ENVIRONMENT": "production", "JWT_SECRET": "x9" * 30})
    assert proc.returncode == 0, proc.stderr[-500:]


def test_seed_refuses_default_or_missing_passwords_in_production(monkeypatch):
    for var in ("SEED_ADMIN_PASSWORD", "SEED_USER_PASSWORD"):
        monkeypatch.delenv(var, raising=False)
    with pytest.raises(SystemExit):
        resolve_passwords("production")
    monkeypatch.setenv("SEED_ADMIN_PASSWORD", DEV_ADMIN_PASSWORD)
    monkeypatch.setenv("SEED_USER_PASSWORD", "Real-Prod-Pass#9")
    with pytest.raises(SystemExit):
        resolve_passwords("production")
    monkeypatch.setenv("SEED_ADMIN_PASSWORD", "Real-Admin-Pass#9")
    assert resolve_passwords("production") == ("Real-Admin-Pass#9", "Real-Prod-Pass#9")


def test_seed_uses_dev_defaults_only_outside_production(monkeypatch):
    for var in ("SEED_ADMIN_PASSWORD", "SEED_USER_PASSWORD"):
        monkeypatch.delenv(var, raising=False)
    assert resolve_passwords("development") == (DEV_ADMIN_PASSWORD, DEV_USER_PASSWORD)


async def test_login_helper_gives_working_headers(client):
    h = await login(client, DEMO_USER1_EMAIL, DEV_USER_PASSWORD)
    assert (await client.get("/auth/me", headers=h)).status_code == 200
