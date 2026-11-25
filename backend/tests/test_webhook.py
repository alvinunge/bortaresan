from typing import Any

from bson import ObjectId

from tests.conftest import book, signed_event


# Posts a signed event and returns the response.
async def send(client: Any, event_type: str, booking_id: str, **obj: Any) -> Any:
    return await client.post("/payments/webhook", **signed_event(event_type, booking_id, **obj))


# A valid completed event marks the booking paid without touching seats; duplicates are no-ops.
async def test_completed_and_duplicate(
    alice: Any, trip: dict[str, Any], db: Any, stripe_fake: Any, new_client: Any
):
    b = (await book(alice[0], trip["_id"], 2)).json()
    hook = new_client()
    done = {"payment_status": "paid", "payment_intent": "pi_1"}
    assert (await send(hook, "checkout.session.completed", b["id"], **done)).status_code == 200
    assert (await send(hook, "checkout.session.completed", b["id"], **done)).status_code == 200
    got = await db.bookings.find_one({"_id": ObjectId(b["id"])})
    assert got["status"] == "paid" and got["stripe_payment_intent"] == "pi_1"
    assert (await db.trips.find_one({"_id": trip["_id"]}))["seats_available"] == 8
    assert stripe_fake.refunds == []


# Unpaid completed sessions and unrelated events change nothing.
async def test_unpaid_and_unrelated(
    alice: Any, trip: dict[str, Any], db: Any, stripe_fake: Any, new_client: Any
):
    b = (await book(alice[0], trip["_id"])).json()
    hook = new_client()
    await send(hook, "checkout.session.completed", b["id"], payment_status="unpaid")
    await send(hook, "charge.refunded", b["id"])
    assert (await db.bookings.find_one({"_id": ObjectId(b["id"])}))["status"] == "pending"


# Bad, missing or wrong-secret signatures and tampered bodies are rejected with no effect.
async def test_invalid_signature(
    alice: Any, trip: dict[str, Any], db: Any, stripe_fake: Any, new_client: Any
):
    b = (await book(alice[0], trip["_id"])).json()
    hook = new_client()
    ev = signed_event("checkout.session.completed", b["id"], payment_status="paid")
    forged = signed_event(
        "checkout.session.completed", b["id"], secret="whsec_other", payment_status="paid"
    )
    tampered = {"content": ev["content"].replace("paid", "paid "), "headers": ev["headers"]}
    for kw in (
        forged,
        tampered,
        {"content": ev["content"]},
        {"content": "{}", "headers": {"stripe-signature": "x"}},
    ):
        assert (await hook.post("/payments/webhook", **kw)).status_code == 400
    assert (await db.bookings.find_one({"_id": ObjectId(b["id"])}))["status"] == "pending"


# With no webhook secret configured the endpoint refuses everything (empty key is forgeable).
async def test_webhook_unconfigured(wired_app: Any, new_client: Any, monkeypatch: Any):
    from app.config import get_settings

    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", "")
    get_settings.cache_clear()
    ev = signed_event("checkout.session.completed", "x" * 24, secret="")
    assert (await new_client().post("/payments/webhook", **ev)).status_code == 503


# An expired session cancels the booking and releases seats once.
async def test_expired_releases_seats(
    alice: Any, trip: dict[str, Any], db: Any, stripe_fake: Any, new_client: Any
):
    b = (await book(alice[0], trip["_id"], 3)).json()
    hook = new_client()
    for _ in range(2):
        assert (await send(hook, "checkout.session.expired", b["id"])).status_code == 200
    assert (await db.bookings.find_one({"_id": ObjectId(b["id"])}))["status"] == "cancelled"
    assert (await db.trips.find_one({"_id": trip["_id"]}))["seats_available"] == 10


# A payment arriving after cancellation is refunded exactly once.
async def test_late_payment_refunded(
    alice: Any, trip: dict[str, Any], db: Any, stripe_fake: Any, new_client: Any
):
    b = (await book(alice[0], trip["_id"], 1)).json()
    await alice[0].post(f"/bookings/{b['id']}/cancel")
    hook = new_client()
    done = {"payment_status": "paid", "payment_intent": "pi_late"}
    await send(hook, "checkout.session.completed", b["id"], **done)
    await send(hook, "checkout.session.completed", b["id"], **done)
    assert stripe_fake.refunds == [("pi_late", b["id"])]
    assert (await db.bookings.find_one({"_id": ObjectId(b["id"])}))["status"] == "refunded"
    assert (await db.trips.find_one({"_id": trip["_id"]}))["seats_available"] == 10
