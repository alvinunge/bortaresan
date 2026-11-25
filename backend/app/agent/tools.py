import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from functools import wraps
from typing import Annotated, Any

from bson import ObjectId
from langchain_core.embeddings import Embeddings
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, InjectedToolCallId, tool
from langgraph.store.base import BaseStore
from langgraph.types import interrupt

from app.bookings import service as bookings
from app.db import Db
from app.errors import ServiceError
from app.rag.retrieval import retrieve
from app.trips import service as trips

MEMORY_MAX_CHARS = 200
MAX_MEMORIES = 50

# Human-friendly SSE labels shown while a tool runs.
TOOL_LABELS = {
    "search_knowledge_base": "Söker i kunskapsbasen…",
    "search_trips": "Söker resor…",
    "get_trip": "Hämtar reseinformation…",
    "get_my_bookings": "Hämtar dina bokningar…",
    "create_booking": "Förbereder bokning…",
    "cancel_booking": "Förbereder avbokning…",
    "save_user_memory": "Sparar i minnet…",
}


# Serializes a tool result for the model (ids and datetimes become strings).
def _dump(value: Any) -> str:
    return json.dumps(value, default=str, ensure_ascii=False)


# Wraps a tool so domain errors (ServiceError) are returned to the model as plain text.
def _safe(fn: Callable[..., Awaitable[str]]) -> Callable[..., Awaitable[str]]:
    @wraps(fn)
    async def wrapper(*args: Any, **kwargs: Any) -> str:
        try:
            return await fn(*args, **kwargs)
        except ServiceError as exc:
            return f"Error: {exc.detail}"

    return wrapper


# Reads the logged-in user's id from the graph config (set by the API, never by the model).
def _user_id(config: RunnableConfig) -> ObjectId:
    return ObjectId(config["configurable"]["user_id"])


# Asks the user to confirm an action; returns True only if they approved.
def _approved(action: str, summary: str, details: dict[str, Any]) -> bool:
    answer = interrupt({"action": action, "summary": summary, "details": details})
    return bool(isinstance(answer, dict) and answer.get("approved"))


# Builds the agent's tools; db, embeddings and store are closed over, the user comes from config.
def build_tools(db: Db, embeddings: Embeddings, store: BaseStore) -> list[BaseTool]:
    @tool(
        description="Search the Bortaresan policy/FAQ knowledge base. Use for any policy question."
    )
    @_safe
    async def search_knowledge_base(query: str) -> str:
        chunks = await retrieve(db, embeddings, query)
        return _dump([{"source": c["source"], "text": c["text"]} for c in chunks])

    @tool(description="Search trips. Dates are ISO 8601; airport is an IATA code like ARN; SEK.")
    @_safe
    async def search_trips(
        opponent: str | None = None,
        departure_airport: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        max_price: int | None = None,
    ) -> str:
        found = await trips.search_trips(
            db, opponent, departure_airport, date_from, date_to, max_price, limit=10
        )
        return _dump(found)

    @tool(description="Get full details of one trip by its id.")
    @_safe
    async def get_trip(trip_id: str) -> str:
        return _dump(await trips.get_trip(db, trip_id))

    @tool(description="List the logged-in user's bookings.")
    @_safe
    async def get_my_bookings(config: RunnableConfig) -> str:
        return _dump(await bookings.list_bookings(db, _user_id(config)))

    @tool(description="Book a trip (1-6 travelers). The user is asked to confirm first.")
    @_safe
    async def create_booking(
        trip_id: str,
        travelers: int,
        config: RunnableConfig,
        tool_call_id: Annotated[str, InjectedToolCallId],
    ) -> str:
        bookings.check_travelers(travelers)
        trip = await trips.get_trip(db, trip_id)
        total = trip["price_sek"] * travelers
        details = {"trip_id": trip_id, "opponent": trip["opponent"], "travelers": travelers}
        summary = f"Boka {trip['opponent']} (borta), {travelers} resenär(er), totalt {total} SEK"
        if not _approved("create_booking", summary, {**details, "total_sek": total}):
            return "The user declined. No booking was made."
        key = f"{config['configurable']['thread_id']}-{tool_call_id}"
        booking = await bookings.create_booking(db, _user_id(config), trip_id, travelers, key)
        return (
            f"Booking {booking['id']} created ({booking['total_sek']} SEK, status "
            f"{booking['status']}). Payment link, include it verbatim in your reply: "
            f"{booking.get('checkout_url')}"
        )

    @tool(description="Cancel one of the user's bookings by id. The user is asked to confirm.")
    @_safe
    async def cancel_booking(booking_id: str, config: RunnableConfig) -> str:
        uid = _user_id(config)
        booking = await bookings.get_booking(db, uid, booking_id)
        if booking["status"] not in ("pending", "paid"):
            return f"Error: booking is already {booking['status']}."
        paid = booking["status"] == "paid"
        summary = (
            f"Avboka {booking['trip']['opponent']} (borta), {booking['travelers']} resenär(er), "
            f"{'betald, full återbetalning' if paid else 'obetald, ingen betalning dragen'}"
        )
        details = {
            "booking_id": booking_id,
            "status": booking["status"],
            "total_sek": booking["total_sek"],
        }
        if not _approved("cancel_booking", summary, details):
            return "The user declined. The booking was not cancelled."
        done = await bookings.cancel_booking(db, uid, booking_id)
        return f"Booking {booking_id} is now {done['status']}."

    @tool(
        description="Save one short durable fact about the user (e.g. preferred departure airport)."
    )
    @_safe
    async def save_user_memory(fact: str, config: RunnableConfig) -> str:
        ns = ("memories", str(_user_id(config)))
        if len(await store.asearch(ns, limit=MAX_MEMORIES)) >= MAX_MEMORIES:
            return "Error: memory is full; ask the user to delete some memories."
        await store.aput(ns, uuid.uuid4().hex, {"text": fact[:MEMORY_MAX_CHARS]})
        return "Saved."

    return [
        search_knowledge_base,
        search_trips,
        get_trip,
        get_my_bookings,
        create_booking,
        cancel_booking,
        save_user_memory,
    ]
