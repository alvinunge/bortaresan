from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from app.auth.deps import CurrentUser
from app.bookings import service
from app.db import Db, get_db

router = APIRouter(prefix="/bookings", tags=["bookings"])
DbDep = Annotated[Db, Depends(get_db)]


class BookingIn(BaseModel):
    trip_id: str
    travelers: Annotated[int, Field(ge=1, le=service.MAX_TRAVELERS)] = 1


# Creates a pending booking + Stripe Checkout URL; requires an Idempotency-Key header.
@router.post("", status_code=201)
async def create(
    body: BookingIn,
    user: CurrentUser,
    db: DbDep,
    idempotency_key: Annotated[str, Header(min_length=8, max_length=128)],
) -> dict[str, Any]:
    return await service.create_booking(
        db, user["_id"], body.trip_id, body.travelers, idempotency_key
    )


# Lists the current user's bookings.
@router.get("")
async def list_mine(user: CurrentUser, db: DbDep) -> list[dict[str, Any]]:
    return await service.list_bookings(db, user["_id"])


# Returns one of the current user's bookings.
@router.get("/{booking_id}")
async def detail(booking_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    return await service.get_booking(db, user["_id"], booking_id)


# Cancels (pending) or refunds (paid) a booking.
@router.post("/{booking_id}/cancel")
async def cancel(booking_id: str, user: CurrentUser, db: DbDep) -> dict[str, Any]:
    return await service.cancel_booking(db, user["_id"], booking_id)
