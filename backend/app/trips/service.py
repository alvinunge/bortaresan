import re
from datetime import datetime
from typing import Any

from app.db import Db, parse_id, to_public
from app.errors import ServiceError


# Searches trips by optional opponent text, airport, kickoff date range and max price (SEK).
async def search_trips(
    db: Db,
    opponent: str | None = None,
    departure_airport: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    max_price: int | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    query: dict[str, Any] = {}
    if opponent:
        query["opponent"] = {"$regex": re.escape(opponent), "$options": "i"}
    if departure_airport:
        query["departure_airport"] = departure_airport.upper()
    if date_from or date_to:
        query["kickoff"] = {
            **({"$gte": date_from} if date_from else {}),
            **({"$lte": date_to} if date_to else {}),
        }
    if max_price is not None:
        query["price_sek"] = {"$lte": max_price}
    cursor = db.trips.find(query).sort("kickoff", 1).limit(limit)
    return [to_public(t) async for t in cursor]


# Fetches one trip by id or raises 404.
async def get_trip(db: Db, trip_id: str) -> dict[str, Any]:
    trip = await db.trips.find_one({"_id": parse_id(trip_id)})
    if trip is None:
        raise ServiceError(404, "Trip not found")
    return to_public(trip)  # type: ignore[no-any-return]
