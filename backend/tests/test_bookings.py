import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId

from app.payments.service import release_expired
from tests.conftest import book, mark_paid


# Seats still available plus seats held by pending/paid bookings always equals the total.
async def assert_no_oversell(db: Any, trip: dict[str, Any]) -> None:
    held = 0
    async for b in db.bookings.find(
        {"trip_id": trip["_id"], "status": {"$in": ["pending", "paid"]}}
    ):
        held += b["travelers"]
    now = await db.trips.find_one({"_id": trip["_id"]})
    assert now["seats_available"] >= 0
    assert now["seats_available"] + held == trip["seats_total"]


# Booking reserves seats, computes the total server-side and returns a trip summary.
async def test_create_booking(alice: Any, trip: dict[str, Any], db: Any, stripe_fake: Any):
    client, _ = alice
    res = await client.post(
        "/bookings",
        json={"trip_id": str(trip["_id"]), "travelers": 2, "total_sek": 1},
        headers={"Idempotency-Key": "key-12345678"},
    )
    body = res.json()
    assert res.status_code == 201 and body["total_sek"] == 6000 and body["status"] == "pending"
    assert body["trip"]["opponent"] == "Malmö FF" and "kickoff" in body["trip"]
    assert stripe_fake.created[0]["total_sek"] == 6000
    assert (await db.trips.find_one({"_id": trip["_id"]}))["seats_available"] == 8
    listed = (await client.get("/bookings")).json()
    assert listed[0]["trip"]["opponent"] == "Malmö FF"
    assert (
        await client.post(
            "/bookings",
            json={"trip_id": str(trip["_id"]), "travelers": 9},
            headers={"Idempotency-Key": "key-87654321"},
        )
    ).status_code == 422
    assert (await client.post("/bookings", json={"trip_id": str(trip["_id"])})).status_code == 422


# Replaying a key returns the same booking; a conflicting replay is rejected; keys are per user.
async def test_idempotency(alice: Any, bob: Any, trip: dict[str, Any], db: Any, stripe_fake: Any):
    a, _ = alice
    first = await book(a, trip["_id"], 2, "same-key-1")
    again = await book(a, trip["_id"], 2, "same-key-1")
    assert again.status_code == 201 and again.json()["id"] == first.json()["id"]
    assert await db.bookings.count_documents({}) == 1 and len(stripe_fake.created) == 1
    assert (await book(a, trip["_id"], 3, "same-key-1")).status_code == 409
    assert (await db.trips.find_one({"_id": trip["_id"]}))["seats_available"] == 8
    other = await book(bob[0], trip["_id"], 1, "same-key-1")
    assert other.status_code == 201 and other.json()["id"] != first.json()["id"]


# Parallel identical requests with one key create exactly one booking.
async def test_idempotency_concurrent(alice: Any, trip: dict[str, Any], db: Any, stripe_fake: Any):
    results = await asyncio.gather(
        *[book(alice[0], trip["_id"], 1, "race-key-1") for _ in range(5)]
    )
    assert {r.json()["id"] for r in results} == {results[0].json()["id"]}
    assert await db.bookings.count_documents({}) == 1
    await assert_no_oversell(db, trip)


# Concurrent bookings for the last seats never oversell.
async def test_concurrent_last_seats(signup: Any, make_trip: Any, db: Any, stripe_fake: Any):
    trip = await make_trip(seats=3)
    users = [(await signup(f"u{i}@example.com"))[0] for i in range(8)]
    results = await asyncio.gather(*[book(c, trip["_id"], 1) for c in users])
    codes = sorted(r.status_code for r in results)
    assert codes == [201] * 3 + [409] * 5
    await assert_no_oversell(db, trip)
    assert (await db.trips.find_one({"_id": trip["_id"]}))["seats_available"] == 0


# Mixed party sizes racing for 5 seats: total booked travelers never exceeds capacity.
async def test_concurrent_mixed_sizes(signup: Any, make_trip: Any, db: Any, stripe_fake: Any):
    trip = await make_trip(seats=5)
    users = [(await signup(f"m{i}@example.com"))[0] for i in range(6)]
    await asyncio.gather(*[book(c, trip["_id"], 2) for c in users])
    assert await db.bookings.count_documents({"trip_id": trip["_id"]}) == 2
    await assert_no_oversell(db, trip)


# A failing payment provider cancels the reservation and frees the seats.
async def test_stripe_failure_releases_seats(
    alice: Any, trip: dict[str, Any], db: Any, stripe_fake: Any, monkeypatch: Any
):
    from app.errors import ServiceError

    async def boom(*_: Any) -> Any:
        raise ServiceError(502, "Payment provider error")

    monkeypatch.setattr("app.payments.stripe_api.create_checkout_session", boom)
    assert (await book(alice[0], trip["_id"], 2)).status_code == 502
    assert (await db.trips.find_one({"_id": trip["_id"]}))["seats_available"] == 10


# Cancelling a pending booking frees seats and expires the Stripe session; a second cancel is 409.
async def test_cancel_pending(alice: Any, trip: dict[str, Any], db: Any, stripe_fake: Any):
    c, _ = alice
    b = (await book(c, trip["_id"], 2)).json()
    res = await c.post(f"/bookings/{b['id']}/cancel")
    assert res.status_code == 200 and res.json()["status"] == "cancelled"
    assert stripe_fake.expired == [f"cs_{b['id']}"] and stripe_fake.refunds == []
    assert (await c.post(f"/bookings/{b['id']}/cancel")).status_code == 409
    assert (await db.trips.find_one({"_id": trip["_id"]}))["seats_available"] == 10


# Cancelling a paid booking refunds once and frees seats; double and concurrent cancels are safe.
async def test_cancel_paid_refund(alice: Any, trip: dict[str, Any], db: Any, stripe_fake: Any):
    c, _ = alice
    b = (await book(c, trip["_id"], 2)).json()
    await mark_paid(db, b["id"])
    res = await c.post(f"/bookings/{b['id']}/cancel")
    assert res.json()["status"] == "refunded"
    assert stripe_fake.refunds == [("pi_test", b["id"])]
    assert (await c.post(f"/bookings/{b['id']}/cancel")).status_code == 409
    assert len(stripe_fake.refunds) == 1
    assert (await db.trips.find_one({"_id": trip["_id"]}))["seats_available"] == 10


# Concurrent cancels of a paid booking release seats exactly once.
async def test_concurrent_cancel(alice: Any, trip: dict[str, Any], db: Any, stripe_fake: Any):
    c, _ = alice
    b = (await book(c, trip["_id"], 2)).json()
    await mark_paid(db, b["id"])
    results = await asyncio.gather(*[c.post(f"/bookings/{b['id']}/cancel") for _ in range(4)])
    assert sorted(r.status_code for r in results) == [200, 409, 409, 409]
    assert (await db.trips.find_one({"_id": trip["_id"]}))["seats_available"] == 10


# The expiry job cancels only overdue pending bookings and releases their seats.
async def test_release_expired(alice: Any, trip: dict[str, Any], db: Any, stripe_fake: Any):
    c, _ = alice
    old = (await book(c, trip["_id"], 2)).json()
    fresh = (await book(c, trip["_id"], 1)).json()
    paid = (await book(c, trip["_id"], 1)).json()
    await mark_paid(db, paid["id"])
    past = datetime.now(UTC) - timedelta(minutes=1)
    await db.bookings.update_many(
        {"_id": {"$in": [ObjectId(old["id"]), ObjectId(paid["id"])]}},
        {"$set": {"expires_at": past}},
    )
    assert await release_expired(db) == 1
    assert await release_expired(db) == 0
    status = {b["id"]: b["status"] for b in (await c.get("/bookings")).json()}
    assert status == {old["id"]: "cancelled", fresh["id"]: "pending", paid["id"]: "paid"}
    assert (await db.trips.find_one({"_id": trip["_id"]}))["seats_available"] == 8
    assert stripe_fake.expired == [f"cs_{old['id']}"]
