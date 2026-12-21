import asyncio

from tests.conftest import sql

FAR = "2031-01-01T"


def body(film_id, fmt_id, start, end, hall="hall-1"):
    return {
        "hall_id": hall,
        "film_id": film_id,
        "film_format_id": fmt_id,
        "start_time": f"{FAR}{start}",
        "end_time": f"{FAR}{end}",
        "available_seats": 24,
    }


def ids():
    return (
        sql("SELECT id FROM films LIMIT 1")[0][0],
        sql("SELECT id FROM film_formats LIMIT 1")[0][0],
    )


async def test_overlapping_showtime_in_same_hall_is_rejected(client, admin):
    f, fmt = ids()
    assert (await client.post("/showtimes/", json=body(f, fmt, "10:00:00", "12:00:00"), headers=admin)).status_code == 201
    r = await client.post("/showtimes/", json=body(f, fmt, "11:00:00", "13:00:00"), headers=admin)
    assert r.status_code == 409 and r.json()["error_code"] == "SHOWTIME_CONFLICT"
    # a later slot in the same hall is fine
    assert (await client.post("/showtimes/", json=body(f, fmt, "14:00:00", "16:00:00"), headers=admin)).status_code == 201


async def test_concurrent_overlapping_showtimes_create_exactly_one(client, admin):
    f, fmt = ids()
    rs = await asyncio.gather(
        *[client.post("/showtimes/", json=body(f, fmt, "10:00:00", "12:00:00"), headers=admin) for _ in range(10)]
    )
    codes = sorted(r.status_code for r in rs)
    rows = sql("SELECT count(*) FROM showtimes WHERE hall_id='hall-1' AND start_time >= '2031-01-01'")[0][0]
    assert codes == [201] + [409] * 9, codes
    assert rows == 1


async def test_back_to_back_showtimes_are_allowed_and_db_rejects_overlap(client, admin):
    import psycopg
    import pytest

    f, fmt = ids()
    assert (await client.post("/showtimes/", json=body(f, fmt, "10:00:00", "12:00:00"), headers=admin)).status_code == 201
    r = await client.post("/showtimes/", json=body(f, fmt, "12:30:00", "14:00:00"), headers=admin)
    assert r.status_code == 201
    # bypassing the API: the constraint itself refuses an overlap
    with pytest.raises(psycopg.errors.ExclusionViolation):
        sql(
            "INSERT INTO showtimes(id,hall_id,film_id,film_format_id,start_time,end_time) "
            "VALUES ('raw-1','hall-1',%s,%s,'2031-01-01 11:00','2031-01-01 11:30')",
            (f, fmt),
        )
