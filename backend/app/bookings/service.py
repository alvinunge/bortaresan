from datetime import UTC, datetime, timedelta
from typing import Any

from bson import ObjectId
from pymongo.errors import DuplicateKeyError

from app.config import get_settings
from app.db import Db, parse_id, to_public
from app.errors import ServiceError
from app.payments import stripe_api

MAX_TRAVELERS = 6


# Raises 422 unless the traveler count is within the allowed range.
def check_travelers(travelers: int) -> None:
    if not 1 <= travelers <= MAX_TRAVELERS:
        raise ServiceError(422, f"Travelers must be between 1 and {MAX_TRAVELERS}")


# Converts bookings to public dicts, each with a minimal trip summary (opponent, kickoff).
async def _present(db: Db, bookings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ids = list({b["trip_id"] for b in bookings})
    cursor = db.trips.find({"_id": {"$in": ids}}, {"opponent": 1, "kickoff": 1})
    trips = {t["_id"]: t async for t in cursor}
    return [to_public({**b, "trip": trips.get(b["trip_id"])}) for b in bookings]


# Atomically moves a booking between statuses and releases its seats; returns the updated booking
# or None if it was not in an allowed source status (so repeats and races are no-ops).
async def transition(
    db: Db,
    booking_id: ObjectId,
    from_statuses: list[str],
    to_status: str,
    extra: dict[str, Any] | None = None,
    release_seats: bool = True,
) -> dict[str, Any] | None:
    async def txn(session: Any) -> dict[str, Any] | None:
        booking = await db.bookings.find_one_and_update(
            {"_id": booking_id, "status": {"$in": from_statuses}},
            {"$set": {"status": to_status, **(extra or {})}},
            return_document=True,
            session=session,
        )
        if booking and release_seats:
            await db.trips.update_one(
                {"_id": booking["trip_id"]},
                {"$inc": {"seats_available": booking["travelers"]}},
                session=session,
            )
        return booking

    async with db.client.start_session() as session:
        return await session.with_transaction(txn)


# Creates a pending booking (reserving seats atomically) and a Stripe Checkout Session.
# Replaying the same Idempotency-Key returns the original booking instead of a new one.
async def create_booking(
    db: Db, user_id: ObjectId, trip_id: str, travelers: int, idempotency_key: str
) -> dict[str, Any]:
    check_travelers(travelers)
    tid = parse_id(trip_id)
    existing = await db.bookings.find_one({"user_id": user_id, "idempotency_key": idempotency_key})
    if existing is None:
        existing = await _reserve(db, user_id, tid, travelers, idempotency_key)
    elif existing["trip_id"] != tid or existing["travelers"] != travelers:
        raise ServiceError(409, "Idempotency-Key was already used with a different request")
    if existing["status"] == "pending" and not existing.get("checkout_url"):
        existing = await _attach_checkout(db, existing)
    return (await _present(db, [existing]))[0]


# Reserves seats and inserts the pending booking in one transaction; 409 if not enough seats.
async def _reserve(
    db: Db, user_id: ObjectId, trip_id: ObjectId, travelers: int, key: str
) -> dict[str, Any]:
    trip = await db.trips.find_one({"_id": trip_id})
    if trip is None:
        raise ServiceError(404, "Trip not found")
    now = datetime.now(UTC)
    ttl = timedelta(minutes=get_settings().booking_ttl_minutes)
    booking: dict[str, Any] = {
        "_id": ObjectId(),
        "user_id": user_id,
        "trip_id": trip_id,
        "travelers": travelers,
        "total_sek": trip["price_sek"] * travelers,
        "status": "pending",
        "idempotency_key": key,
        "created_at": now,
        "expires_at": now + ttl,
    }

    async def txn(session: Any) -> None:
        res = await db.trips.update_one(
            {"_id": trip_id, "seats_available": {"$gte": travelers}},
            {"$inc": {"seats_available": -travelers}},
            session=session,
        )
        if res.modified_count == 0:
            raise ServiceError(409, "Not enough seats available")
        await db.bookings.insert_one(booking, session=session)

    try:
        async with db.client.start_session() as session:
            await session.with_transaction(txn)
    except DuplicateKeyError:  # concurrent double submit with the same key
        found = await db.bookings.find_one({"user_id": user_id, "idempotency_key": key})
        if found is None:
            raise
        return found
    return booking


# Creates the Stripe session for a pending booking; on failure cancels it and frees the seats.
async def _attach_checkout(db: Db, booking: dict[str, Any]) -> dict[str, Any]:
    trip = await db.trips.find_one({"_id": booking["trip_id"]})
    name = f"Bortaresan: {trip['opponent']} away" if trip else "Bortaresan trip"
    try:
        session = await stripe_api.create_checkout_session(
            str(booking["_id"]),
            name,
            booking["total_sek"],
            booking["travelers"],
            get_settings().booking_ttl_minutes,
        )
    except ServiceError:
        await transition(db, booking["_id"], ["pending"], "cancelled")
        raise
    updates = {"stripe_session_id": session.id, "checkout_url": session.url}
    await db.bookings.update_one({"_id": booking["_id"]}, {"$set": updates})
    return {**booking, **updates}


# Lists the user's bookings, newest first.
async def list_bookings(db: Db, user_id: ObjectId) -> list[dict[str, Any]]:
    cursor = db.bookings.find({"user_id": user_id}).sort("created_at", -1)
    return await _present(db, [b async for b in cursor])


# Fetches one of the user's bookings or raises 404 (other users' bookings look missing).
async def get_booking(db: Db, user_id: ObjectId, booking_id: str) -> dict[str, Any]:
    return (await _present(db, [await _owned(db, user_id, booking_id)]))[0]


# Loads a booking owned by the user as a raw document, else 404.
async def _owned(db: Db, user_id: ObjectId, booking_id: str) -> dict[str, Any]:
    booking = await db.bookings.find_one({"_id": parse_id(booking_id), "user_id": user_id})
    if booking is None:
        raise ServiceError(404, "Booking not found")
    return booking


# Cancels a pending booking, or refunds a paid one; seats are released in both cases.
async def cancel_booking(db: Db, user_id: ObjectId, booking_id: str) -> dict[str, Any]:
    booking = await _owned(db, user_id, booking_id)
    now = datetime.now(UTC)
    if booking["status"] == "pending":
        if booking.get("stripe_session_id"):
            await stripe_api.expire_session(booking["stripe_session_id"])
        updated = await transition(
            db, booking["_id"], ["pending"], "cancelled", {"cancelled_at": now}
        )
    elif booking["status"] == "paid":
        await stripe_api.refund_payment(booking["stripe_payment_intent"], booking_id)
        updated = await transition(db, booking["_id"], ["paid"], "refunded", {"refunded_at": now})
    else:
        raise ServiceError(409, f"Booking is already {booking['status']}")
    if updated is None:  # status changed concurrently (e.g. paid just now); report current state
        raise ServiceError(409, "Booking changed state, please retry")
    return (await _present(db, [updated]))[0]
