import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

from app.bookings.service import transition
from app.db import Db, parse_id
from app.payments import stripe_api

log = logging.getLogger(__name__)
SWEEP_INTERVAL_S = 60


# Handles a verified Stripe event; safe to call repeatedly with the same event.
async def handle_event(db: Db, event: dict[str, Any]) -> None:
    obj = event["data"]["object"]
    booking_id = (obj.get("metadata") or {}).get("booking_id")
    if event["type"] not in ("checkout.session.completed", "checkout.session.expired"):
        return
    if not booking_id:
        return
    bid = parse_id(booking_id)
    if event["type"] == "checkout.session.expired":
        await transition(db, bid, ["pending"], "cancelled", {"cancelled_at": datetime.now(UTC)})
    elif obj.get("payment_status") == "paid":
        paid = await transition(
            db,
            bid,
            ["pending"],
            "paid",
            {"paid_at": datetime.now(UTC), "stripe_payment_intent": obj.get("payment_intent")},
            release_seats=False,
        )
        if paid is None:
            await _refund_if_late(db, bid, obj.get("payment_intent"))


# A payment arriving after the booking was cancelled/expired is refunded; duplicates do nothing.
async def _refund_if_late(db: Db, booking_id: Any, payment_intent: str | None) -> None:
    booking = await db.bookings.find_one({"_id": booking_id})
    if booking and booking["status"] == "cancelled" and payment_intent:
        await stripe_api.refund_payment(payment_intent, str(booking_id))
        await db.bookings.update_one(
            {"_id": booking_id, "status": "cancelled"},
            {"$set": {"status": "refunded", "refunded_at": datetime.now(UTC)}},
        )


# Cancels pending bookings past their expiry and releases their seats; returns how many.
async def release_expired(db: Db) -> int:
    count = 0
    query = {"status": "pending", "expires_at": {"$lte": datetime.now(UTC)}}
    async for booking in db.bookings.find(query, {"_id": 1, "stripe_session_id": 1}):
        if booking.get("stripe_session_id"):
            await stripe_api.expire_session(booking["stripe_session_id"])
        done = await transition(
            db, booking["_id"], ["pending"], "cancelled", {"cancelled_at": datetime.now(UTC)}
        )
        count += done is not None
    return count


# Background loop that releases expired pending bookings until cancelled.
async def sweep_forever(db: Db) -> None:
    while True:
        try:
            await release_expired(db)
        except Exception:
            log.exception("Expiry sweep failed")
        await asyncio.sleep(SWEEP_INTERVAL_S)
