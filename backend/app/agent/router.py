import time
from collections import defaultdict, deque
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from langgraph.types import Command
from pydantic import BaseModel, Field

from app.agent import service
from app.auth.deps import CurrentUser
from app.db import Db, get_db
from app.errors import ServiceError

router = APIRouter(tags=["chat"])
DbDep = Annotated[Db, Depends(get_db)]

RATE_LIMIT = 20  # messages per user per minute
RATE_WINDOW_SECONDS = 60
_recent: dict[str, deque[float]] = defaultdict(deque)


# Per-user sliding-window rate limit. In-memory (per process); production uses Redis.
async def rate_limit(user: CurrentUser) -> None:
    now = time.monotonic()
    hits = _recent[str(user["_id"])]
    while hits and now - hits[0] > RATE_WINDOW_SECONDS:
        hits.popleft()
    if len(hits) >= RATE_LIMIT:
        raise ServiceError(429, "Too many messages, please slow down")
    hits.append(now)


class ChatIn(BaseModel):
    message: Annotated[str, Field(min_length=1, max_length=2000)]
    thread_id: str | None = None


class ConfirmIn(BaseModel):
    thread_id: str
    approved: bool


# Wraps a turn generator as a Server-Sent Events response.
def _sse_response(
    request: Request, db: Db, user_id: Any, thread_id: str, graph_input: Any
) -> StreamingResponse:
    turn = service.stream_turn(request.app.state.graph, db, user_id, thread_id, graph_input)
    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(turn, media_type="text/event-stream", headers=headers)


# Sends a user message and streams the assistant's reply.
@router.post("/chat", dependencies=[Depends(rate_limit)])
async def chat(body: ChatIn, request: Request, user: CurrentUser, db: DbDep) -> StreamingResponse:
    thread_id = await service.start_thread(db, user["_id"], body.message, body.thread_id)
    graph_input = {"messages": [("user", body.message)]}
    return _sse_response(request, db, user["_id"], thread_id, graph_input)


# Resumes a paused thread with the user's approve/decline decision and streams the result.
@router.post("/chat/confirm")
async def confirm(
    body: ConfirmIn, request: Request, user: CurrentUser, db: DbDep
) -> StreamingResponse:
    await service.owned_thread(db, user["_id"], body.thread_id)
    if not await service.pending_confirm(request.app.state.graph, body.thread_id):
        raise ServiceError(409, "Nothing is waiting for confirmation")
    resume: Command[Any] = Command(resume={"approved": body.approved})
    return _sse_response(request, db, user["_id"], body.thread_id, resume)


# Lists the user's chat threads, newest first.
@router.get("/chat/threads")
async def list_threads(user: CurrentUser, db: DbDep) -> list[dict[str, Any]]:
    cursor = db.chat_threads.find({"user_id": user["_id"]}).sort("updated_at", -1)
    return [
        {"thread_id": t["thread_id"], "title": t["title"], "updated_at": t["updated_at"]}
        async for t in cursor
    ]


# Returns a thread's messages and any pending confirmation.
@router.get("/chat/threads/{thread_id}")
async def get_thread(
    thread_id: str, request: Request, user: CurrentUser, db: DbDep
) -> dict[str, Any]:
    await service.owned_thread(db, user["_id"], thread_id)
    graph = request.app.state.graph
    state = await graph.aget_state({"configurable": {"thread_id": thread_id}})
    return {
        "thread_id": thread_id,
        "messages": service.public_messages(state.values.get("messages", [])),
        "pending_confirm": state.interrupts[0].value if state.interrupts else None,
    }


# Deletes a thread and its checkpoints.
@router.delete("/chat/threads/{thread_id}", status_code=204)
async def delete_thread(thread_id: str, request: Request, user: CurrentUser, db: DbDep) -> Response:
    await service.owned_thread(db, user["_id"], thread_id)
    await request.app.state.graph.checkpointer.adelete_thread(thread_id)
    await db.chat_threads.delete_one({"thread_id": thread_id, "user_id": user["_id"]})
    return Response(status_code=204)


# Lists what the assistant remembers about the user.
@router.get("/me/memories")
async def list_memories(request: Request, user: CurrentUser) -> list[dict[str, Any]]:
    items = await request.app.state.store.asearch(("memories", str(user["_id"])), limit=100)
    return [{"id": i.key, "text": i.value["text"], "updated_at": i.updated_at} for i in items]


# Deletes one memory.
@router.delete("/me/memories/{memory_id}", status_code=204)
async def delete_memory(memory_id: str, request: Request, user: CurrentUser) -> Response:
    await request.app.state.store.adelete(("memories", str(user["_id"])), memory_id)
    return Response(status_code=204)


# Forgets everything the assistant remembers about the user.
@router.delete("/me/memories", status_code=204)
async def delete_all_memories(request: Request, user: CurrentUser) -> Response:
    store = request.app.state.store
    ns = ("memories", str(user["_id"]))
    for item in await store.asearch(ns, limit=1000):
        await store.adelete(ns, item.key)
    return Response(status_code=204)
