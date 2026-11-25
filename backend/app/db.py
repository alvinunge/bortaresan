from typing import Any

from bson import ObjectId
from fastapi import Request
from pymongo import ASCENDING, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase

from app.config import get_settings
from app.errors import ServiceError

Db = AsyncDatabase[dict[str, Any]]


# Creates the async Mongo client (lazy: no connection until first use).
def create_client() -> AsyncMongoClient[dict[str, Any]]:
    return AsyncMongoClient(get_settings().mongodb_uri, tz_aware=True)


# FastAPI dependency returning the database held on app.state by the lifespan.
def get_db(request: Request) -> Db:
    db: Db = request.app.state.db
    return db


# Parses a string into an ObjectId or raises a 404 (unknown ids look like missing docs).
def parse_id(value: str) -> ObjectId:
    if not ObjectId.is_valid(value):
        raise ServiceError(404, "Not found")
    return ObjectId(value)


# Converts a Mongo document to a JSON-safe dict (_id -> id, ObjectIds -> str, recursively).
def to_public(value: Any) -> Any:
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, list):
        return [to_public(v) for v in value]
    if isinstance(value, dict):
        return {("id" if k == "_id" else k): to_public(v) for k, v in value.items()}
    return value


def _schema(required: list[str], props: dict[str, Any]) -> dict[str, Any]:
    return {"$jsonSchema": {"bsonType": "object", "required": required, "properties": props}}


_STR = {"bsonType": "string"}
_DATE = {"bsonType": "date"}
_INT = {"bsonType": "int", "minimum": 0}
_OID = {"bsonType": "objectId"}

VALIDATORS: dict[str, dict[str, Any]] = {
    "users": _schema(
        ["email", "password_hash", "name", "created_at"],
        {
            "email": _STR,
            "password_hash": _STR,
            "name": _STR,
            "home_airport": {"bsonType": ["string", "null"]},
            "created_at": _DATE,
        },
    ),
    "trips": _schema(
        ["opponent", "kickoff", "departure_airport", "price_sek", "seats_total", "seats_available"],
        {
            "opponent": _STR,
            "kickoff": _DATE,
            "departure_airport": _STR,
            "price_sek": _INT,
            "seats_total": _INT,
            "seats_available": _INT,
        },
    ),
    "bookings": _schema(
        [
            "user_id",
            "trip_id",
            "travelers",
            "total_sek",
            "status",
            "idempotency_key",
            "created_at",
            "expires_at",
        ],
        {
            "user_id": _OID,
            "trip_id": _OID,
            "travelers": {"bsonType": "int", "minimum": 1},
            "total_sek": _INT,
            "status": {"enum": ["pending", "paid", "cancelled", "refunded"]},
            "idempotency_key": _STR,
            "created_at": _DATE,
            "expires_at": _DATE,
        },
    ),
}


# Creates each collection with its validator, or updates the validator if it exists (idempotent).
async def ensure_validators(db: Db) -> None:
    existing = set(await db.list_collection_names())
    for name, validator in VALIDATORS.items():
        if name in existing:
            await db.command("collMod", name, validator=validator, validationLevel="strict")
        else:
            await db.create_collection(name, validator=validator)


# Creates all indexes and validators; safe to run on every startup.
async def ensure_indexes(db: Db) -> None:
    await ensure_validators(db)
    await db.users.create_index("email", unique=True)
    await db.trips.create_index([("kickoff", ASCENDING), ("departure_airport", ASCENDING)])
    await db.trips.create_index("price_sek")
    await db.trips.create_index(
        ["opponent", "kickoff", "departure_airport"], unique=True, name="trip_natural_key"
    )
    # Idempotency keys are scoped per user so one user can never collide with or read another's.
    await db.bookings.create_index(
        [("user_id", ASCENDING), ("idempotency_key", ASCENDING)], unique=True
    )
    await db.bookings.create_index([("user_id", ASCENDING), ("created_at", -1)])
    # Not a TTL index: expired pending bookings must release seats, not just vanish.
    await db.bookings.create_index(
        "expires_at", partialFilterExpression={"status": "pending"}, name="pending_expiry"
    )
    await db.bookings.create_index("stripe_session_id", sparse=True)
