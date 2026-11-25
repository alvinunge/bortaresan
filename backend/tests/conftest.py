import hmac
import json
import os
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from bson import ObjectId
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from pymongo import AsyncMongoClient, MongoClient

from app.agent.graph import build_graph
from app.agent.tools import build_tools
from app.auth import security
from app.config import get_settings
from app.db import Db, ensure_indexes
from app.main import app
from tests.fakes import FakeEmbeddings, FakeModel

WEBHOOK_SECRET = "whsec_test_secret"
DEFAULT_URI = "mongodb://localhost:27017/?directConnection=true"
# Start the database with: docker run -d -p 27017:27017 mongodb/mongodb-atlas-local:latest


# Session fixture: a throwaway database name on the test MongoDB; skips when unreachable and
# drops the database afterwards.
@pytest.fixture(scope="session")
def mongo() -> Iterator[tuple[str, str]]:
    uri = os.environ.get("MONGODB_TEST_URI", DEFAULT_URI)
    client: MongoClient[dict[str, Any]] = MongoClient(uri, serverSelectionTimeoutMS=2000)
    try:
        client.admin.command("ping")
    except Exception:
        pytest.skip(f"MongoDB not reachable at {uri} (see tests/conftest.py to start one)")
    name = f"bortaresan_test_{uuid.uuid4().hex[:8]}"
    yield uri, name
    client.drop_database(name)
    client.close()


# Autouse: test settings via env (no real keys), fresh settings cache and rate-limit state.
@pytest.fixture(autouse=True)
def settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("JWT_SECRET", "test-secret-test-secret-test-secret-0123")
    monkeypatch.setenv("STRIPE_SECRET_KEY", "sk_test_fake")
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", WEBHOOK_SECRET)
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:3000")
    get_settings.cache_clear()
    security._attempts.clear()
    yield
    get_settings.cache_clear()


# A clean database per test (collections emptied, indexes and validators ensured once per test).
@pytest.fixture
async def db(mongo: tuple[str, str]) -> AsyncIterator[Db]:
    uri, name = mongo
    client: AsyncMongoClient[dict[str, Any]] = AsyncMongoClient(uri, tz_aware=True)
    database = client[name]
    for coll in await database.list_collection_names():
        if not coll.startswith("system."):
            await database[coll].delete_many({})
    await ensure_indexes(database)
    yield database
    await client.close()


class StripeFake(SimpleNamespace):
    """Records calls made at the app.payments.stripe_api boundary."""

    created: list[dict[str, Any]]
    refunds: list[tuple[str, str]]
    expired: list[str]


# Replaces every Stripe call with a recording fake (no network).
@pytest.fixture
def stripe_fake(monkeypatch: pytest.MonkeyPatch) -> StripeFake:
    fake = StripeFake(created=[], refunds=[], expired=[])

    async def create(booking_id: str, name: str, total: int, travelers: int, ttl: int) -> Any:
        fake.created.append({"booking_id": booking_id, "total_sek": total, "travelers": travelers})
        return SimpleNamespace(id=f"cs_{booking_id}", url=f"https://pay.test/{booking_id}")

    async def refund(payment_intent: str, booking_id: str) -> None:
        fake.refunds.append((payment_intent, booking_id))

    async def expire(session_id: str) -> None:
        fake.expired.append(session_id)

    monkeypatch.setattr("app.payments.stripe_api.create_checkout_session", create)
    monkeypatch.setattr("app.payments.stripe_api.refund_payment", refund)
    monkeypatch.setattr("app.payments.stripe_api.expire_session", expire)
    return fake


# The app wired to the test database and a fake-model agent graph (lifespan is not run).
@pytest.fixture
async def wired_app(db: Db, stripe_fake: StripeFake) -> Any:
    store = InMemoryStore()
    model = FakeModel(messages=iter([]))
    tools = build_tools(db, FakeEmbeddings(), store)
    app.state.db = db
    app.state.store = store
    app.state.model = model
    app.state.graph = build_graph(model, tools, InMemorySaver(), store)
    return app


# Factory for independent HTTP clients (each has its own cookie jar, i.e. its own user).
@pytest.fixture
async def new_client(wired_app: Any) -> AsyncIterator[Callable[[], httpx.AsyncClient]]:
    clients: list[httpx.AsyncClient] = []

    def make() -> httpx.AsyncClient:
        c = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=wired_app), base_url="http://test/api"
        )
        clients.append(c)
        return c

    yield make
    for c in clients:
        await c.aclose()


# Signs up a user on a fresh client and returns (client, user json).
@pytest.fixture
def signup(new_client: Callable[[], httpx.AsyncClient]) -> Callable[..., Any]:
    async def go(email: str = "a@example.com", password: str = "correct-horse-1") -> Any:
        c = new_client()
        res = await c.post("/auth/signup", json={"email": email, "password": password, "name": "T"})
        assert res.status_code == 201, res.text
        return c, res.json()

    return go


@pytest.fixture
async def alice(signup: Callable[..., Any]) -> tuple[httpx.AsyncClient, dict[str, Any]]:
    return await signup("alice@example.com")  # type: ignore[no-any-return]


@pytest.fixture
async def bob(signup: Callable[..., Any]) -> tuple[httpx.AsyncClient, dict[str, Any]]:
    return await signup("bob@example.com")  # type: ignore[no-any-return]


# Inserts a trip with the given seats and returns its document.
@pytest.fixture
def make_trip(db: Db) -> Callable[..., Any]:
    async def go(seats: int = 10, **over: Any) -> dict[str, Any]:
        trip = {
            "opponent": "Malmö FF",
            "kickoff": datetime(2027, 5, 1, 15, tzinfo=UTC),
            "departure_airport": "ARN",
            "price_sek": 3000,
            "seats_total": seats,
            "seats_available": seats,
            **over,
        }
        trip["_id"] = (await db.trips.insert_one(trip)).inserted_id
        return trip

    return go


@pytest.fixture
async def trip(make_trip: Callable[..., Any]) -> dict[str, Any]:
    return await make_trip()  # type: ignore[no-any-return]


# Books via the API with the given idempotency key.
async def book(
    client: httpx.AsyncClient, trip_id: Any, travelers: int = 1, key: str | None = None
) -> httpx.Response:
    return await client.post(
        "/bookings",
        json={"trip_id": str(trip_id), "travelers": travelers},
        headers={"Idempotency-Key": key or uuid.uuid4().hex},
    )


# Builds a Stripe webhook request (body, headers) signed with the test secret.
def signed_event(
    event_type: str, booking_id: str, *, secret: str = WEBHOOK_SECRET, **obj: Any
) -> dict[str, Any]:
    event = {
        "id": f"evt_{uuid.uuid4().hex}",
        "object": "event",
        "type": event_type,
        "data": {"object": {"metadata": {"booking_id": booking_id}, **obj}},
    }
    body = json.dumps(event)
    ts = int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.{body}".encode(), sha256).hexdigest()
    return {"content": body, "headers": {"stripe-signature": f"t={ts},v1={sig}"}}


# Marks a booking paid directly in the database (as the webhook would).
async def mark_paid(db: Db, booking_id: str) -> None:
    await db.bookings.update_one(
        {"_id": ObjectId(booking_id)},
        {"$set": {"status": "paid", "stripe_payment_intent": "pi_test"}},
    )


# A datetime in the past, for expiry tests.
PAST = datetime.now(UTC) - timedelta(hours=1)
