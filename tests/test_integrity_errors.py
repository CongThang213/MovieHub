from tests.conftest import sql


async def test_duplicate_film_format_name_is_a_409_not_a_500(client, admin):
    body = {"name": "IMAX-test", "description": "big", "surcharge": 10}
    assert (await client.post("/film-formats/", json=body, headers=admin)).status_code == 201
    r = await client.post("/film-formats/", json=body, headers=admin)
    assert r.status_code == 409 and r.json()["error_code"] == "ALREADY_EXISTS"
    assert sql("SELECT count(*) FROM film_formats WHERE name='IMAX-test'")[0][0] == 1
    assert "psycopg" not in r.text and "INSERT" not in r.text  # no SQL leaked


async def test_unknown_hall_is_a_422_not_a_500(client, admin):
    f = sql("SELECT id FROM films LIMIT 1")[0][0]
    fmt = sql("SELECT id FROM film_formats LIMIT 1")[0][0]
    r = await client.post(
        "/showtimes/",
        json={
            "hall_id": "no-such-hall",
            "film_id": f,
            "film_format_id": fmt,
            "start_time": "2032-01-01T10:00:00",
            "end_time": "2032-01-01T12:00:00",
        },
        headers=admin,
    )
    assert r.status_code == 422 and r.json()["error_code"] == "REFERENCED_RESOURCE_NOT_FOUND"


async def test_deleting_a_referenced_row_is_a_409(client, admin):
    r = await client.delete("/halls/hall-1", headers=admin)
    assert r.status_code == 409 and r.json()["error_code"] == "RESOURCE_IN_USE", r.text
    assert sql("SELECT count(*) FROM halls WHERE id='hall-1'")[0][0] == 1
