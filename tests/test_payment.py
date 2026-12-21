

async def _booking(client, user1):
    r = await client.post(
        "/bookings/",
        json={"showtime_id": "show-1", "booking_seat_ids": ["seat-1-A1"]},
        headers=user1,
    )
    return r.json()["id"]


def _pay(client, booking_id, headers):
    return client.post(
        f"/payment/bookings/{booking_id}/payments",
        json={"payment_method_id": "pm-vnpay"},
        headers={**headers, "Idempotency-Key": "k-1"},
    )


async def test_owner_can_create_payment_and_gets_signed_url(client, user1):
    r = await _pay(client, await _booking(client, user1), user1)
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "pending" and body["amount"] == 80000
    assert "vnp_SecureHash" in body["payment_url"]


async def test_other_user_cannot_pay_for_someone_elses_booking(client, admin, user1, user2):
    bid = await _booking(client, user1)
    assert (await _pay(client, bid, user2)).status_code == 403
    assert (await _pay(client, bid, admin)).status_code == 201


async def test_payment_details_are_owner_only(client, user1, user2):
    bid = await _booking(client, user1)
    pid = (await _pay(client, bid, user1)).json()["id"]
    assert (await client.get(f"/payment/payments/{pid}", headers=user1)).status_code == 200
    assert (await client.get(f"/payment/payments/{pid}", headers=user2)).status_code == 403


async def test_payment_requires_authentication(client):
    r = await client.post(
        "/payment/bookings/x/payments",
        json={"payment_method_id": "pm-vnpay"},
        headers={"Idempotency-Key": "k"},
    )
    assert r.status_code == 401
