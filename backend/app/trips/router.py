from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query

from app.db import Db, get_db
from app.trips import service

router = APIRouter(prefix="/trips", tags=["trips"])


# Lists trips, optionally filtered; sorted by kickoff.
@router.get("")
async def list_trips(
    db: Annotated[Db, Depends(get_db)],
    opponent: str | None = Query(None, max_length=100),
    departure_airport: str | None = Query(None, min_length=3, max_length=3),
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    max_price: int | None = Query(None, ge=0),
    limit: int = Query(50, ge=1, le=100),
) -> list[dict[str, Any]]:
    return await service.search_trips(
        db, opponent, departure_airport, date_from, date_to, max_price, limit
    )


# Returns one trip.
@router.get("/{trip_id}")
async def trip_detail(trip_id: str, db: Annotated[Db, Depends(get_db)]) -> dict[str, Any]:
    return await service.get_trip(db, trip_id)
