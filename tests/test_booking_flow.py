from datetime import datetime, timedelta

from tests.conftest import sql


def book(client, headers, seats, show="show-1"):
    return client.post(
        "/bookings/",
        json={"showtime_id": show, "booking_seat_ids": seats},
        headers=headers,
    )


async def test_browse_catalog_and_seat_map(client, user1):
    films = (await client.get("/films/")).json()["films"]
    assert len(films) == 3
    st = await client.get("/showtimes/film/film-1")
    assert st.status_code == 200 and st.json()["cinemas"]
    layout = (await client.get("/halls/hall-1/layout", headers=user1)).json()
    assert [len(r["seats"]) for r in layout["rows"]] == [8, 8, 8]


async def test_create_booking_computes_price_from_seat_category(client, user1):
    r = await book(client, user1, ["seat-1-A1", "seat-1-C1"])  # standard + vip
    assert r.status_code == 201
    assert r.json()["total_price"] == 80000 + 120000
    assert r.json()["status"] == "created"
    assert len(r.json()["booking_seats"]) == 2


async def test_same_seat_cannot_be_booked_twice(client, user1, user2):
    assert (await book(client, user1, ["seat-1-A1"])).status_code == 201
    r = await book(client, user2, ["seat-1-A1"])
    assert r.status_code == 409
    assert r.json()["error_code"] == "SEAT_ALREADY_RESERVED"


async def test_conflicting_request_books_nothing(client, user1, user2):
    await book(client, user1, ["seat-1-A2"])
    r = await book(client, user2, ["seat-1-A3", "seat-1-A2"])
    assert r.status_code == 409
    rows = sql("SELECT count(*) FROM booking_seats WHERE seat_id='seat-1-A3'")
    assert rows[0][0] == 0  # all-or-nothing


async def test_same_seat_on_different_showtime_is_independent(client, user1, user2):
    assert (await book(client, user1, ["seat-1-A1"], "show-1")).status_code == 201
    assert (await book(client, user2, ["seat-1-A1"], "show-2")).status_code == 201


async def test_unknown_seat_and_showtime(client, user1):
    assert (await book(client, user1, ["no-such-seat"])).status_code == 404
    assert (await book(client, user1, ["seat-1-A1"], "no-show")).status_code == 404


async def test_seat_from_another_hall_is_rejected(client, user1):
    sql(
        "INSERT INTO halls(id,cinema_id,name,capacity) VALUES ('hall-x','cinema-1','X',1);"
        "INSERT INTO seat_rows(id,hall_id,row_label,row_order) VALUES ('row-x','hall-x','Z',1);"
        "INSERT INTO seats(id,row_id,category_id,seat_number,is_accessible) "
        "VALUES ('seat-x','row-x','cat-standard',1,false)"
    )
    assert (await book(client, user1, ["seat-x"])).status_code == 404


async def test_cancelling_a_booking_frees_its_seats(client, admin, user1, user2):
    b = (await book(client, user1, ["seat-1-B1"])).json()
    assert (await book(client, user2, ["seat-1-B1"])).status_code == 409
    r = await client.put(
        f"/bookings/{b['id']}", json={"status": "cancelled"}, headers=admin
    )
    assert r.status_code == 200
    assert (await book(client, user2, ["seat-1-B1"])).status_code == 201


async def test_unpaid_hold_expires_and_seat_becomes_available(client, user1, user2):
    b = (await book(client, user1, ["seat-1-B2"])).json()
    assert (await book(client, user2, ["seat-1-B2"])).status_code == 409
    sql(
        "UPDATE bookings SET created_at=%s WHERE id=%s",
        (datetime.now() - timedelta(minutes=16), b["id"]),
    )
    assert (await book(client, user2, ["seat-1-B2"])).status_code == 201
    status = sql("SELECT status FROM bookings WHERE id=%s", (b["id"],))[0][0]
    assert status == "cancelled"


async def test_hold_within_ttl_is_kept(client, user1, user2):
    b = (await book(client, user1, ["seat-1-B3"])).json()
    sql(
        "UPDATE bookings SET created_at=%s WHERE id=%s",
        (datetime.now() - timedelta(minutes=5), b["id"]),
    )
    assert (await book(client, user2, ["seat-1-B3"])).status_code == 409


async def test_background_sweep_releases_expired_holds(client, user1):
    from src.main import container

    b = (await book(client, user1, ["seat-1-B4"])).json()
    sql(
        "UPDATE bookings SET created_at=%s WHERE id=%s",
        (datetime.now() - timedelta(minutes=30), b["id"]),
    )
    expired = await container.use_cases.expire_stale_bookings_use_case().execute()
    assert expired == 1
    assert sql("SELECT active FROM booking_seats WHERE booking_id=%s", (b["id"],))[0][0] is False
