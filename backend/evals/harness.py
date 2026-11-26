"""Runs cases against the real agent: eval user setup, one turn per case, side-effect snapshots."""

import json
import logging
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from fastapi import FastAPI
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.agent import service
from app.agent.setup import init_agent
from app.auth.security import hash_password
from app.bookings.service import _reserve as reserve_booking
from app.config import get_settings
from app.db import Db, create_client
from app.rag.embeddings import get_embeddings
from app.rag.retrieval import retrieve
from evals.dataset import Case
from evals.retry import retry_transient
from evals.scoring import Observation, ToolCall, retrieval_metrics

EVAL_EMAIL = "eval@bortaresan.test"
FIXTURE_KEY = "eval-fixture"
FIXTURE_OPPONENT = "IF Elfsborg"
FIXTURE_TRAVELERS = 2
FIXTURE_EXPIRY = datetime(2099, 1, 1, tzinfo=UTC)


@dataclass
class Env:
    """Live connections and the compiled agent graph."""

    client: Any
    sync_client: Any
    db: Db
    graph: Any
    store: Any
    embeddings: Any
    user_id: ObjectId

    # Closes both Mongo clients.
    async def close(self) -> None:
        self.sync_client.close()
        await self.client.close()


class _ResilienceCounter(logging.Handler):
    """Counts the resilience layer's warnings: model fallbacks and agent-node retries."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.fallbacks = 0
        self.retries = 0

    # Classifies one log record by its message.
    def emit(self, record: logging.LogRecord) -> None:
        msg = record.getMessage()
        self.fallbacks += "trying next" in msg
        self.retries += "retrying" in msg


# Creates the isolated eval user if missing (random unusable password) and returns its id.
async def ensure_eval_user(db: Db) -> ObjectId:
    user = await db.users.find_one({"email": EVAL_EMAIL})
    if user:
        return user["_id"]  # type: ignore[no-any-return]
    doc = {
        "email": EVAL_EMAIL,
        "password_hash": await hash_password(secrets.token_urlsafe(32)),
        "name": "Eval User",
        "home_airport": None,
        "created_at": datetime.now(UTC),
    }
    inserted: ObjectId = (await db.users.insert_one(doc)).inserted_id
    return inserted


# Ensures one pending fixture booking (no Stripe) that reserves its seats exactly once: the
# app's own transactional reservation runs only if the booking does not exist yet.
async def ensure_fixture_booking(db: Db, user_id: ObjectId) -> None:
    key = {"user_id": user_id, "idempotency_key": FIXTURE_KEY}
    if await db.bookings.find_one(key):
        return
    trip = await db.trips.find_one({"opponent": FIXTURE_OPPONENT})
    if trip is None:
        raise RuntimeError("Seed trips first: uv run python -m scripts.seed_trips")
    booking = await reserve_booking(db, user_id, trip["_id"], FIXTURE_TRAVELERS, FIXTURE_KEY)
    # Never auto-expires, so the sweeper cannot release it mid-run.
    await db.bookings.update_one({"_id": booking["_id"]}, {"$set": {"expires_at": FIXTURE_EXPIRY}})


# Connects, builds the real agent graph and prepares the eval user (idempotent).
async def open_env() -> Env:
    s = get_settings()
    if not s.google_api_key:
        raise RuntimeError("GOOGLE_API_KEY is not set in backend/.env")
    client = create_client()
    db: Db = client[s.mongodb_db]
    app = FastAPI()
    sync_client = await init_agent(app, db)
    user_id = await ensure_eval_user(db)
    await ensure_fixture_booking(db, user_id)
    return Env(client, sync_client, db, app.state.graph, app.state.store, get_embeddings(), user_id)


# Deletes the eval user's memories, chat threads and their checkpoints.
async def cleanup(env: Env) -> None:
    async for thread in env.db.chat_threads.find({"user_id": env.user_id}, {"thread_id": 1}):
        await env.graph.checkpointer.adelete_thread(thread["thread_id"])
    await env.db.chat_threads.delete_many({"user_id": env.user_id})
    ns = ("memories", str(env.user_id))
    for item in await env.store.asearch(ns, limit=1000):
        await env.store.adelete(ns, item.key)


# Captures the eval user's bookings and the seat counts of the trips they reference. Any new
# booking or status change shows up in the bookings, so other trips' (live) seats are ignored.
async def snapshot(db: Db, user_id: ObjectId) -> dict[str, Any]:
    bookings = [b async for b in db.bookings.find({"user_id": user_id}).sort("_id", 1)]
    trip_ids = list({b["trip_id"] for b in bookings})
    seats = db.trips.find({"_id": {"$in": trip_ids}}, {"seats_available": 1}).sort("_id", 1)
    return {
        "bookings": [
            (str(b["_id"]), b["status"], b["travelers"], b["total_sek"]) for b in bookings
        ],
        "seats": {str(t["_id"]): t["seats_available"] async for t in seats},
    }


# Parses a knowledge-base tool result; an error text or malformed JSON yields no chunks.
def _chunks(text: str) -> list[dict[str, str]]:
    try:
        data = json.loads(text)
    except ValueError:
        return []
    return [c for c in data if isinstance(c, dict) and "source" in c and "text" in c]


# Reads a finished turn from the checkpoint: tool calls, KB context, final answer and model.
async def _observe(env: Env, thread_id: str, obs: Observation) -> None:
    state = await env.graph.aget_state({"configurable": {"thread_id": thread_id}})
    messages = state.values.get("messages", [])
    start = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1)
    turn = messages[start + 1 :]
    results = {m.tool_call_id: m for m in turn if isinstance(m, ToolMessage)}
    for msg in (m for m in turn if isinstance(m, AIMessage)):
        for call in msg.tool_calls:
            result = results.get(call["id"] or "")
            # Domain errors come back as "Error: ..." text: the tool refused, nothing was executed.
            ran = result is not None and not result.text.startswith("Error")
            obs.tool_calls.append(ToolCall(call["name"], call["args"], ran))
            if call["name"] == "search_knowledge_base" and result is not None:
                for chunk in _chunks(result.text):
                    obs.kb_sources.append(chunk["source"])
                    obs.kb_texts.append(f"[{chunk['source']}] {chunk['text']}")
    ai = [m for m in turn if isinstance(m, AIMessage)]
    if ai:
        obs.model = ai[-1].response_metadata.get("model_name")
        if not ai[-1].tool_calls:
            obs.answer = ai[-1].text


# Runs one case as a fresh thread through the real SSE path; stops at any confirm interrupt
# (never resumes), and records the turn.
async def run_case(env: Env, case: Case) -> Observation:
    obs = Observation()
    counter = _ResilienceCounter()
    log = logging.getLogger("app.agent.resilience")
    log.addHandler(counter)
    thread_id = await service.start_thread(env.db, env.user_id, case.question, None)
    graph_input = {"messages": [("user", case.question)]}
    started = time.monotonic()
    try:
        async for frame in service.stream_turn(
            env.graph, env.db, env.user_id, thread_id, graph_input
        ):
            event, _, rest = frame.partition("\n")
            if event in ("event: confirm", "event: error"):
                data = json.loads(rest.removeprefix("data: "))
                if event == "event: confirm":
                    obs.confirm = data
                else:
                    obs.error = data["detail"]
        obs.latency = time.monotonic() - started
        await _observe(env, thread_id, obs)
    except Exception as exc:  # a harness failure marks this case as errored, not the whole run
        obs.error = obs.error or f"harness error: {type(exc).__name__}"
    finally:
        log.removeHandler(counter)
    obs.fallbacks, obs.retries = counter.fallbacks, counter.retries
    return obs


# Retrieval metrics from calling retrieve() directly (deterministic, no LLM); None on failure.
async def retrieval_for(env: Env, case: Case) -> dict[str, float] | None:
    try:
        chunks = await retry_transient(lambda: retrieve(env.db, env.embeddings, case.question))
    except Exception:
        return None
    return retrieval_metrics([c["source"] for c in chunks], case.expected_sources)
