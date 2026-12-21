import pytest

from config.environment_config import EnvironmentSettings
from tests.conftest import USER1_ID

J = {"content-type": "application/json"}


# --- fake-auth safety switch -------------------------------------------------
def test_fake_auth_is_off_by_default(monkeypatch):
    monkeypatch.delenv("FAKE_AUTH_ENABLED", raising=False)
    assert EnvironmentSettings(_env_file=None).fake_auth_enabled is False


@pytest.mark.parametrize("env", ["production", "PROD", "Production"])
def test_app_refuses_fake_auth_in_production(env):
    s = EnvironmentSettings(_env_file=None, environment=env, fake_auth_enabled=True)
    with pytest.raises(RuntimeError, match="Refusing to start"):
        s.validate_safety()


def test_fake_auth_allowed_outside_production():
    EnvironmentSettings(
        _env_file=None, environment="development", fake_auth_enabled=True
    ).validate_safety()


# --- authentication ----------------------------------------------------------
async def test_public_read_needs_no_token(client):
    assert (await client.get("/films/")).status_code == 200
    assert (await client.get("/showtimes/film/film-1")).status_code == 200


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/genres/"),
        ("POST", "/showtimes/"),
        ("POST", "/banners/"),
        ("PATCH", "/genres/genre-action"),
        ("DELETE", "/genres/genre-action"),
        ("POST", "/bookings/"),
        ("GET", "/bookings/"),
        ("GET", "/vouchers/"),
    ],
)
async def test_write_and_private_routes_require_token(client, method, path):
    r = await client.request(method, path, json={})
    assert r.status_code == 401


async def test_invalid_token_rejected(client):
    r = await client.get("/bookings/", headers={"Authorization": "Bearer garbage"})
    assert r.status_code == 401


# --- authorization (RBAC) ----------------------------------------------------
@pytest.mark.parametrize(
    "method,path,body",
    [
        ("POST", "/genres/", {"name": "x"}),
        ("POST", "/vouchers/", {"code": "FREE", "discount_rate": 100, "max_usage": 5}),
        ("GET", "/vouchers/", None),
        ("POST", "/halls/", {"cinema_id": "cinema-1", "name": "H", "capacity": 1}),
        ("POST", "/showtimes/", {}),
        ("DELETE", "/genres/genre-action", None),
        ("GET", "/bookings/", None),
    ],
)
async def test_customer_cannot_use_admin_routes(client, method, path, body, user1):
    r = await client.request(method, path, json=body, headers=user1)
    assert r.status_code == 403, r.text


async def test_admin_can_manage_catalog(client, admin):
    r = await client.post("/genres/", json={"name": "Horror"}, headers=admin)
    assert r.status_code == 201
    assert (await client.get("/bookings/", headers=admin)).status_code == 200


async def test_customer_can_read_hall_layout(client, user1):
    r = await client.get("/halls/hall-1/layout", headers=user1)
    assert r.status_code == 200
    assert r.json()["total_seats"] == 24


async def test_users_cannot_read_each_others_bookings(client, admin, user1, user2):
    b = await client.post(
        "/bookings/",
        json={"showtime_id": "show-1", "booking_seat_ids": ["seat-1-A1"]},
        headers=user1,
    )
    assert b.status_code == 201
    bid = b.json()["id"]
    other = user2
    assert (await client.get(f"/bookings/{bid}", headers=other)).status_code == 403
    assert (
        await client.get(f"/bookings/users/{USER1_ID}/bookings", headers=other)
    ).status_code == 403
    assert (await client.get(f"/bookings/{bid}", headers=user1)).status_code == 200
    assert (await client.get(f"/bookings/{bid}", headers=admin)).status_code == 200
    mine = await client.get(f"/bookings/users/{USER1_ID}/bookings", headers=user1)
    assert mine.status_code == 200 and len(mine.json()) == 1
