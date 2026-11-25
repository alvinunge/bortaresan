import asyncio
import contextlib
import json
import logging
import time
import uuid
from collections.abc import AsyncGenerator, AsyncIterator
from datetime import UTC, datetime
from typing import Any

from bson import ObjectId
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from app.agent.resilience import OVERLOAD_MESSAGE, is_transient, status_code
from app.agent.tools import TOOL_LABELS
from app.config import get_settings
from app.db import Db
from app.errors import ServiceError

log = logging.getLogger(__name__)
TITLE_CHARS = 60
HEARTBEAT_SECONDS = 15


# Formats one Server-Sent Event frame.
def sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


# Loads a chat thread owned by the user, else 404 (other users' threads look missing).
async def owned_thread(db: Db, user_id: ObjectId, thread_id: str) -> dict[str, Any]:
    thread = await db.chat_threads.find_one({"thread_id": thread_id, "user_id": user_id})
    if thread is None:
        raise ServiceError(404, "Thread not found")
    return thread


# Creates a thread for the first message or verifies ownership of an existing one.
async def start_thread(db: Db, user_id: ObjectId, message: str, thread_id: str | None) -> str:
    if thread_id:
        await owned_thread(db, user_id, thread_id)
        return thread_id
    new_id = uuid.uuid4().hex
    await db.chat_threads.insert_one(
        {
            "thread_id": new_id,
            "user_id": user_id,
            "title": message.strip()[:TITLE_CHARS],
            "updated_at": datetime.now(UTC),
        }
    )
    return new_id


# Returns the pending confirmation payload of a thread, or None.
async def pending_confirm(graph: CompiledStateGraph[Any, Any, Any, Any], thread_id: str) -> Any:
    state = await graph.aget_state({"configurable": {"thread_id": thread_id}})
    return state.interrupts[0].value if state.interrupts else None


# Runs the graph and yields the SSE frames of the turn (no done event); `state["streamed"]`
# tells the caller whether unconfirmed answer text is currently on the client's screen.
async def _turn_events(
    graph: CompiledStateGraph[Any, Any, Any, Any],
    thread_id: str,
    user_id: ObjectId,
    graph_input: dict[str, Any] | Command[Any],
    state: dict[str, bool],
) -> AsyncGenerator[str]:
    config: RunnableConfig = {"configurable": {"thread_id": thread_id, "user_id": str(user_id)}}
    # A new message id inside the same graph step means the model call was retried (or fell
    # back); if the failed attempt already streamed text, tell the client to discard it.
    step: Any = None
    msg_id: str | None = None
    try:
        async for chunk, meta in graph.astream(graph_input, config, stream_mode="messages"):
            # meta is the metadata dict in v1 "messages" mode (stubs type it too loosely)
            if not isinstance(chunk, AIMessage) or meta.get("langgraph_node") != "agent":  # type: ignore[union-attr]
                continue
            if meta.get("langgraph_step") != step:  # type: ignore[union-attr]
                step, msg_id, state["streamed"] = meta.get("langgraph_step"), chunk.id, False  # type: ignore[union-attr]
            elif chunk.id != msg_id:
                if state["streamed"]:
                    yield sse("reset", {})
                msg_id, state["streamed"] = chunk.id, False
            for call in chunk.tool_calls:
                if call["name"]:
                    label = TOOL_LABELS.get(call["name"], "Arbetar…")
                    yield sse("tool", {"name": call["name"], "label": label})
            if chunk.text:
                state["streamed"] = True
                yield sse("token", {"text": chunk.text})
        pending = await pending_confirm(graph, thread_id)
        if pending:
            yield sse("confirm", pending)
    except Exception as exc:
        # Type and status only: exception text can echo prompt or tool-argument data.
        log.error("chat turn failed: %s (status=%s)", type(exc).__name__, status_code(exc))
        if state["streamed"]:  # never leave a half answer on screen; nothing of it was checkpointed
            yield sse("reset", {})
        detail = (
            OVERLOAD_MESSAGE if is_transient(exc) else "Something went wrong, please try again."
        )
        yield sse("error", {"detail": detail})


# Runs a turn (new user message or resume command) and yields its SSE frames. A ping comment
# goes out every `heartbeat` s so proxies keep the stream open; after `turn_timeout` s the turn
# is cancelled (so nothing partial is checkpointed) and the client gets reset/error/done. If the
# client disconnects, this generator is cancelled and the finally block stops the turn.
async def stream_turn(
    graph: CompiledStateGraph[Any, Any, Any, Any],
    db: Db,
    user_id: ObjectId,
    thread_id: str,
    graph_input: dict[str, Any] | Command[Any],
    turn_timeout: float | None = None,
    heartbeat: float = HEARTBEAT_SECONDS,
) -> AsyncIterator[str]:
    budget = turn_timeout or get_settings().chat_turn_timeout_seconds
    deadline = time.monotonic() + budget
    yield sse("thread", {"thread_id": thread_id})
    state = {"streamed": False}
    events = _turn_events(graph, thread_id, user_id, graph_input, state)
    pending = asyncio.ensure_future(anext(events))
    try:
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                log.warning("chat turn exceeded its %ss budget, stopping", budget)
                if state["streamed"]:
                    yield sse("reset", {})
                yield sse("error", {"detail": OVERLOAD_MESSAGE})
                break
            done, _ = await asyncio.wait({pending}, timeout=min(heartbeat, left))
            if not done:
                yield ": ping\n\n"
                continue
            try:
                frame = pending.result()
            except StopAsyncIteration:
                break
            pending = asyncio.ensure_future(anext(events))
            yield frame
    finally:
        pending.cancel()
        with contextlib.suppress(asyncio.CancelledError, StopAsyncIteration):
            await pending
        await events.aclose()
    await db.chat_threads.update_one(
        {"thread_id": thread_id}, {"$set": {"updated_at": datetime.now(UTC)}}
    )
    yield sse("done", {})


# Converts stored graph messages to the {role, content} shape the frontend renders.
def public_messages(messages: list[BaseMessage]) -> list[dict[str, str]]:
    return [
        {"role": "user" if isinstance(m, HumanMessage) else "assistant", "content": m.text}
        for m in messages
        if m.type in ("human", "ai") and m.text
    ]
