"""Concurrency tests: many users fight for the same seat; exactly one may win."""
import asyncio
from collections import Counter

import psycopg
import pytest

from tests.conftest import PG_DSN, sql, user_headers

USERS = 20


async def _book(client, uid, show, seat):
    r = await client.post(
        "/bookings/",
        json={"showtime_id": show, "booking_seat_ids": [seat]},
        headers=user_headers(uid),
    )
    return r.status_code


@pytest.mark.parametrize("seat", ["seat-1-A1", "seat-1-A2", "seat-1-A3"])
async def test_only_one_of_20_concurrent_bookings_wins(client, seat):
    codes = await asyncio.gather(
        *[_book(client, f"load-{i}", "show-1", seat) for i in range(1, USERS + 1)]
    )
    assert Counter(codes) == {201: 1, 409: USERS - 1}
    active = sql(
        "SELECT count(*) FROM booking_seats WHERE showtime_id='show-1' "
        "AND seat_id=%s AND active",
        (seat,),
    )[0][0]
    assert active == 1


async def test_concurrent_bookings_of_overlapping_seat_sets_never_double_book(client):
    """Users ask for overlapping pairs; no seat may end up with two active holds."""
    pairs = [("seat-1-A1", "seat-1-A2"), ("seat-1-A2", "seat-1-A3"), ("seat-1-A3", "seat-1-A1")]

    async def go(i):
        r = await client.post(
            "/bookings/",
            json={"showtime_id": "show-1", "booking_seat_ids": list(pairs[i % 3])},
            headers=user_headers(f"load-{i + 1}"),
        )
        return r.status_code

    await asyncio.gather(*[go(i) for i in range(USERS)])
    dup = sql(
        "SELECT seat_id, count(*) FROM booking_seats WHERE active "
        "GROUP BY showtime_id, seat_id HAVING count(*) > 1"
    )
    assert dup == []


def test_database_itself_rejects_a_second_active_hold():
    """The guarantee lives in the DB: even bypassing the API, a duplicate fails."""
    with psycopg.connect(PG_DSN) as conn:
        conn.execute(
            "INSERT INTO bookings(id,user_id,status,created_at) VALUES "
            "('b1','demo-user-1','created',now()),('b2','demo-user-2','created',now())"
        )
        conn.execute(
            "INSERT INTO booking_seats(id,booking_id,showtime_id,seat_id,active) "
            "VALUES ('x1','b1','show-1','seat-1-A1',true)"
        )
        conn.commit()
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(
                "INSERT INTO booking_seats(id,booking_id,showtime_id,seat_id,active) "
                "VALUES ('x2','b2','show-1','seat-1-A1',true)"
            )
        conn.rollback()
        # an inactive (released) row for the same seat is fine
        conn.execute(
            "INSERT INTO booking_seats(id,booking_id,showtime_id,seat_id,active) "
            "VALUES ('x3','b2','show-1','seat-1-A1',false)"
        )


async def test_redis_temporary_hold_only_one_of_20_wins(client, redis_flush):
    async def reserve(i):
        r = await client.post(
            "/seat-booking/showtimes/show-1/reserve",
            json={"seat_ids": ["seat-1-A4"], "ttl": 60},
            headers=user_headers(f"load-{i}"),
        )
        return r.status_code, r.json()["success_count"]

    out = await asyncio.gather(*[reserve(i) for i in range(1, USERS + 1)])
    assert Counter(out) == {(200, 1): 1, (200, 0): USERS - 1}


async def test_redis_hold_expires_after_ttl(client, redis_flush):
    url = "/seat-booking/showtimes/show-1/reserve"
    r1 = await client.post(url, json={"seat_ids": ["seat-1-A5"], "ttl": 1}, headers=user_headers("load-1"))
    assert r1.json()["success_count"] == 1
    r2 = await client.post(url, json={"seat_ids": ["seat-1-A5"], "ttl": 60}, headers=user_headers("load-2"))
    assert r2.json()["success_count"] == 0
    await asyncio.sleep(1.5)
    r3 = await client.post(url, json={"seat_ids": ["seat-1-A5"], "ttl": 60}, headers=user_headers("load-2"))
    assert r3.json()["success_count"] == 1
