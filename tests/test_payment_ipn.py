"""VNPay IPN handling and "hold while paying".

The IPN requests below are signed locally with the documented VNPay algorithm
(HMAC-SHA512 over the sorted, URL-encoded vnp_* params, key = VNPAY_HASH_SECRET).
This exercises OUR handler; it is not a call to the real VNPay sandbox.
"""
import asyncio
import hashlib
import hmac
import urllib.parse
from datetime import datetime, timedelta

from tests.conftest import sql

SECRET = "x"  # VNPAY_HASH_SECRET in conftest


def sign(params: dict) -> dict:
    query = "&".join(
        f"{k}={urllib.parse.quote_plus(str(v))}" for k, v in sorted(params.items())
    )
    return {**params, "vnp_SecureHash": hmac.new(SECRET.encode(), query.encode(), hashlib.sha512).hexdigest()}


async def start_payment(client, headers, seat="seat-1-A1", key="k-1"):
    b = (
        await client.post(
            "/bookings/",
            json={"showtime_id": "show-1", "booking_seat_ids": [seat]},
            headers=headers,
        )
    ).json()
    p = (
        await client.post(
            f"/payment/bookings/{b['id']}/payments",
            json={"payment_method_id": "pm-vnpay"},
            headers={**headers, "Idempotency-Key": key},
        )
    ).json()
    return b, p


def ipn_params(payment, code="00", amount=None, txn_ref=None):
    return sign(
        {
            "vnp_TxnRef": txn_ref or payment["id"].replace("-", ""),
            "vnp_Amount": int((amount if amount is not None else payment["amount"]) * 100),
            "vnp_ResponseCode": code,
            "vnp_TransactionNo": "14000001",
            "vnp_TmnCode": "x",
        }
    )


async def ipn(client, params):
    r = await client.get("/payment/IPN", params=params)
    assert r.status_code == 200
    return r.json()


def state(booking_id, payment_id):
    b = sql("SELECT status FROM bookings WHERE id=%s", (booking_id,))[0][0]
    p = sql("SELECT status, external_txn_id FROM payments WHERE id=%s", (payment_id,))[0]
    return b, p


async def test_txn_ref_fits_vnpay_limit(client, user1):
    _, p = await start_payment(client, user1)
    ref = urllib.parse.parse_qs(urllib.parse.urlparse(p["payment_url"]).query)["vnp_TxnRef"][0]
    assert len(ref) == 32 <= 34


async def test_successful_ipn_marks_booking_paid_and_issues_tickets(client, user1):
    b, p = await start_payment(client, user1)
    assert await ipn(client, ipn_params(p)) == {"RspCode": "00", "Message": "Confirm Success"}
    assert state(b["id"], p["id"]) == ("paid", ("success", "14000001"))
    codes = sql("SELECT ticket_code FROM booking_seats WHERE booking_id=%s", (b["id"],))
    assert all(c[0] for c in codes)


async def test_replayed_ipn_is_acknowledged_but_changes_nothing(client, user1):
    b, p = await start_payment(client, user1)
    await ipn(client, ipn_params(p))
    before = sql("SELECT ticket_code, purchased_at FROM booking_seats WHERE booking_id=%s", (b["id"],))
    assert (await ipn(client, ipn_params(p)))["RspCode"] == "02"
    assert sql("SELECT ticket_code, purchased_at FROM booking_seats WHERE booking_id=%s", (b["id"],)) == before


async def test_concurrent_duplicate_ipns_are_processed_once(client, user1):
    b, p = await start_payment(client, user1)
    results = await asyncio.gather(*[ipn(client, ipn_params(p)) for _ in range(10)])
    codes = sorted(r["RspCode"] for r in results)
    assert codes == ["00"] + ["02"] * 9
    assert state(b["id"], p["id"])[0] == "paid"


async def test_bad_signature_amount_and_unknown_order_are_rejected(client, user1):
    b, p = await start_payment(client, user1)
    tampered = {**ipn_params(p), "vnp_Amount": 100}
    assert (await ipn(client, tampered))["RspCode"] == "97"
    assert (await ipn(client, {"vnp_TxnRef": "x"}))["RspCode"] == "97"  # no hash at all
    assert (await ipn(client, ipn_params(p, amount=1)))["RspCode"] == "04"
    assert (await ipn(client, ipn_params(p, txn_ref="0" * 32)))["RspCode"] == "01"
    assert (await ipn(client, ipn_params(p, txn_ref="not-a-uuid")))["RspCode"] == "01"
    assert state(b["id"], p["id"]) == ("created", ("pending", p["id"]))


async def test_failed_payment_cancels_booking_and_frees_the_seat(client, user1, user2):
    b, p = await start_payment(client, user1)
    assert (await ipn(client, ipn_params(p, code="24")))["RspCode"] == "00"
    assert state(b["id"], p["id"]) == ("cancelled", ("failed", p["id"]))
    r = await client.post(
        "/bookings/",
        json={"showtime_id": "show-1", "booking_seat_ids": ["seat-1-A1"]},
        headers=user2,
    )
    assert r.status_code == 201


async def test_payment_confirmed_after_expiry_is_flagged_for_refund(client, user1):
    b, p = await start_payment(client, user1)
    sql("UPDATE bookings SET status='cancelled' WHERE id=%s", (b["id"],))
    assert (await ipn(client, ipn_params(p)))["RspCode"] == "00"
    status, (pay_status, _) = state(b["id"], p["id"])
    assert status == "cancelled" and pay_status == "success"  # booking is NOT resurrected
    meta = sql("SELECT metadata->>'needs_refund' FROM payments WHERE id=%s", (p["id"],))[0][0]
    assert meta == "true"


# ---- hold is extended while a payment is in progress -------------------------

async def _age(booking_id, minutes):
    sql(
        "UPDATE bookings SET created_at=%s WHERE id=%s",
        (datetime.now() - timedelta(minutes=minutes), booking_id),
    )


async def test_hold_survives_while_payment_is_pending(client, user1):
    from src.main import container

    b, p = await start_payment(client, user1)
    await _age(b["id"], 20)  # past the 15-minute hold, payment started just now
    assert await container.use_cases.expire_stale_bookings_use_case().execute() == 0
    assert state(b["id"], p["id"])[0] == "created"


async def test_hold_expires_when_payment_was_started_long_ago(client, user1):
    from src.main import container

    b, p = await start_payment(client, user1)
    await _age(b["id"], 20)
    sql("UPDATE payments SET created_at=%s WHERE id=%s", (datetime.now() - timedelta(minutes=20), p["id"]))
    assert await container.use_cases.expire_stale_bookings_use_case().execute() == 1


async def test_repeated_payment_attempts_cannot_extend_a_hold_forever(client, user1):
    from src.main import container

    b, p = await start_payment(client, user1)
    await _age(b["id"], 31)  # beyond hold (15) + grace (15)
    assert await container.use_cases.expire_stale_bookings_use_case().execute() == 1
