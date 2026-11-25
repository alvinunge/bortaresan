import asyncio
import json
from collections.abc import Iterator
from typing import Any, cast

import pytest
from bson import ObjectId
from google.genai.errors import ClientError, ServerError
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AIMessageChunk
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command, RetryPolicy

from app.agent.graph import build_graph
from app.agent.resilience import OVERLOAD_MESSAGE, retry_on
from app.agent.service import public_messages, stream_turn
from app.agent.tools import build_tools
from tests.fakes import FakeModel, ScriptedModel

USER = str(ObjectId())
TRIP = {"id": "t1", "opponent": "Malmö FF", "price_sek": 3000}
CONFIG: Any = {"configurable": {"thread_id": "th1", "user_id": USER}}


# Builds a graph whose model replays the given messages; returns (graph, store, created keys).
def make_graph(
    monkeypatch: pytest.MonkeyPatch, replies: list[AIMessage]
) -> tuple[Any, InMemoryStore, list[str]]:
    keys: list[str] = []

    async def fake_get_trip(db: Any, trip_id: str) -> dict[str, Any]:
        return TRIP

    async def fake_create(db: Any, uid: ObjectId, trip_id: str, n: int, key: str) -> dict[str, Any]:
        keys.append(key)
        return {
            "id": "b1",
            "total_sek": 3000 * n,
            "status": "pending",
            "checkout_url": "https://pay/b1",
        }

    monkeypatch.setattr("app.trips.service.get_trip", fake_get_trip)
    monkeypatch.setattr("app.bookings.service.create_booking", fake_create)
    store = InMemoryStore()
    tools = build_tools(None, None, store)  # type: ignore[arg-type]
    model = FakeModel(messages=iter(replies))
    return build_graph(model, tools, InMemorySaver(), store), store, keys


def booking_call() -> AIMessage:
    call = {"name": "create_booking", "args": {"trip_id": "t1", "travelers": 2}, "id": "call1"}
    return AIMessage(content="One moment", tool_calls=[call])  # fake streaming needs text


# agent -> tools -> agent cycle: memory saved by a tool, then a final answer.
async def test_tool_cycle_and_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    call = {"name": "save_user_memory", "args": {"fact": "Prefers ARN"}, "id": "c1"}
    graph, store, _ = make_graph(
        monkeypatch, [AIMessage(content="", tool_calls=[call]), AIMessage(content="Noted!")]
    )
    out = await graph.ainvoke({"messages": [("user", "I fly from ARN")]}, CONFIG)
    assert [m.type for m in out["messages"]] == ["human", "ai", "tool", "ai"]
    assert public_messages(out["messages"])[-1] == {"role": "assistant", "content": "Noted!"}
    assert [i.value["text"] for i in await store.asearch(("memories", USER))] == ["Prefers ARN"]


# create_booking pauses with an interrupt; approving resumes and returns the checkout URL.
async def test_interrupt_approve(monkeypatch: pytest.MonkeyPatch) -> None:
    graph, _, keys = make_graph(
        monkeypatch, [booking_call(), AIMessage(content="Pay: https://pay/b1")]
    )
    await graph.ainvoke({"messages": [("user", "book it")]}, CONFIG)
    state = await graph.aget_state(CONFIG)
    payload = state.interrupts[0].value
    assert payload["action"] == "create_booking" and payload["details"]["total_sek"] == 6000
    assert keys == []
    out = await graph.ainvoke(Command(resume={"approved": True}), CONFIG)
    assert keys == ["th1-call1"]
    assert "https://pay/b1" in out["messages"][-2].content
    assert not (await graph.aget_state(CONFIG)).interrupts


# Declining aborts without creating a booking and tells the model.
async def test_interrupt_decline(monkeypatch: pytest.MonkeyPatch) -> None:
    graph, _, keys = make_graph(
        monkeypatch, [booking_call(), AIMessage(content="Okay, cancelled.")]
    )
    await graph.ainvoke({"messages": [("user", "book it")]}, CONFIG)
    out = await graph.ainvoke(Command(resume={"approved": False}), CONFIG)
    assert keys == []
    assert "declined" in out["messages"][-2].content


class FakeDb:
    """Minimal db stub: only chat_threads.update_one is used by stream_turn."""

    class chat_threads:  # noqa: N801
        # Accepts and ignores the timestamp update.
        @staticmethod
        async def update_one(*_: Any) -> None:
            return None


# stream_turn emits thread, tool, confirm and done events, then token events after approval.
async def test_sse_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    graph, _, _ = make_graph(monkeypatch, [booking_call(), AIMessage(content="Pay now")])
    uid = ObjectId(USER)
    first = [
        f
        async for f in stream_turn(
            graph, cast(Any, FakeDb()), uid, "th1", {"messages": [("user", "hi")]}
        )
    ]
    names = [f.split("\n")[0] for f in first]
    assert names[0] == "event: thread" and names[-1] == "event: done"
    assert "event: tool" in names and "event: confirm" in names
    resumed = [
        f
        async for f in stream_turn(
            graph, cast(Any, FakeDb()), uid, "th1", Command(resume={"approved": True})
        )
    ]
    assert any(f.startswith("event: token") for f in resumed)
    assert "event: confirm" not in "".join(resumed)


def overload() -> ServerError:
    return ServerError(503, {"error": {"message": "high demand", "status": "UNAVAILABLE"}})


FAST_RETRY = RetryPolicy(initial_interval=0.01, jitter=False, max_attempts=3, retry_on=retry_on)


# Runs one turn on a resilient graph and returns (event names, token text, error detail).
async def run_resilient(
    primary: ScriptedModel, fallbacks: list[ScriptedModel], thread: str = "r1"
) -> tuple[list[str], str, str]:
    graph = build_graph(primary, [], InMemorySaver(), InMemoryStore(), fallbacks, FAST_RETRY)
    return await collect(graph, thread)


# Streams a turn and parses frames into (event names, concatenated visible text, error detail).
async def collect(graph: Any, thread: str) -> tuple[list[str], str, str]:
    frames = [
        f
        async for f in stream_turn(
            graph, cast(Any, FakeDb()), ObjectId(USER), thread, {"messages": [("user", "hi")]}
        )
    ]
    names, text, error = [], "", ""
    for f in frames:
        if f.startswith(":"):  # heartbeat comment
            continue
        name = f.split("\n")[0].removeprefix("event: ")
        data = json.loads(f.split("\n")[1].removeprefix("data: "))
        names.append(name)
        if name == "reset":
            text = ""
        elif name == "token":
            text += data["text"]
        elif name == "error":
            error = data["detail"]
    return names, text, error


# A 503 before any output moves on to the fallback model.
async def test_fallback_on_503() -> None:
    primary = ScriptedModel(script=iter([overload()]))
    fallback = ScriptedModel(script=iter([["Hello"]]), model="fb")
    names, text, error = await run_resilient(primary, [fallback])
    assert text == "Hello" and not error and "reset" not in names


# A 503 mid-stream retries the node; reset clears the partial text so nothing is duplicated.
async def test_midstream_retry_emits_reset() -> None:
    primary = ScriptedModel(script=iter([["Hel", overload()], ["Hello there"]]))
    names, text, error = await run_resilient(primary, [])
    assert "reset" in names and not error
    assert names.index("reset") > names.index("token")
    assert text == "Hello there"


# When every attempt fails: Swedish overload message, no half answer saved, a resend works.
async def test_all_attempts_fail_then_resend() -> None:
    script = iter([overload(), ["Hi", overload()], overload(), ["Back again"]])
    graph = build_graph(
        ScriptedModel(script=script), [], InMemorySaver(), InMemoryStore(), [], FAST_RETRY
    )
    _, text, error = await collect(graph, "r2")
    assert error == OVERLOAD_MESSAGE and text == ""
    state = await graph.aget_state({"configurable": {"thread_id": "r2"}})
    assert not any(m.type == "ai" for m in state.values["messages"])
    _, text, error = await collect(graph, "r2")
    assert text == "Back again" and not error


# A non-transient error (400) is neither retried nor sent to a fallback.
async def test_non_transient_not_retried() -> None:
    bad = ClientError(400, {"error": {"message": "bad", "status": "INVALID_ARGUMENT"}})
    primary = ScriptedModel(script=iter([bad, ["never"]]))
    fallback = ScriptedModel(script=iter([["never"]]))
    _, text, error = await run_resilient(primary, [fallback])
    assert error == "Something went wrong, please try again." and text == ""
    assert next(primary.script) == ["never"] and next(fallback.script) == ["never"]


# Content-block lists (gemini-3.5-*) stream and are stored as plain text.
async def test_content_blocks() -> None:
    blocks = [[{"type": "text", "text": "Gre"}], [{"type": "text", "text": "en"}]]
    primary = ScriptedModel(script=iter([blocks]))
    graph = build_graph(primary, [], InMemorySaver(), InMemoryStore(), [], FAST_RETRY)
    _, text, _ = await collect(graph, "r3")
    assert text == "Green"
    state = await graph.aget_state({"configurable": {"thread_id": "r3"}})
    assert public_messages(state.values["messages"])[-1]["content"] == "Green"


# A model that sleeps past the per-call timeout before answering.
class SlowModel(ScriptedModel):
    delay: float = 0.5
    cancelled: bool = False

    # Streams the script, sleeping at each SLEEP marker.
    async def _astream(
        self, messages: Any, stop: Any = None, run_manager: Any = None, **kw: Any
    ) -> Any:
        item = next(self.script)
        for part in item:
            if part == "SLEEP":
                try:
                    await asyncio.sleep(self.delay)
                except asyncio.CancelledError:
                    self.cancelled = True
                    raise
            else:
                yield ChatGenerationChunk(message=AIMessageChunk(content=part))


# A call slower than the per-call timeout moves on to the fallback model.
async def test_timeout_falls_back() -> None:
    primary = SlowModel(script=iter([["SLEEP", "late"]]))
    fallback = ScriptedModel(script=iter([["Hello"]]), model="fb")
    graph = build_graph(
        primary, [], InMemorySaver(), InMemoryStore(), [fallback], FAST_RETRY, model_timeout=0.05
    )
    names, text, error = await collect(graph, "t1")
    assert text == "Hello" and not error and "reset" not in names


# A model that stalls mid-stream times out; reset clears the partial text, then a clean answer.
async def test_timeout_midstream_reset() -> None:
    primary = SlowModel(script=iter([["Hel", "SLEEP"], ["Hello there"]]))
    graph = build_graph(
        primary, [], InMemorySaver(), InMemoryStore(), [], FAST_RETRY, model_timeout=0.05
    )
    names, text, error = await collect(graph, "t2")
    assert "reset" in names and not error and text == "Hello there"


# Exceeding the turn budget: reset (partial text shown), Swedish error, done, nothing checkpointed.
async def test_turn_budget_exceeded() -> None:
    primary = SlowModel(script=iter([["Hel", "SLEEP"]]), delay=5)
    graph = build_graph(primary, [], InMemorySaver(), InMemoryStore(), [], FAST_RETRY)
    frames = [
        f
        async for f in stream_turn(
            graph,
            cast(Any, FakeDb()),
            ObjectId(USER),
            "t3",
            {"messages": [("user", "hi")]},
            turn_timeout=0.2,
            heartbeat=0.05,
        )
    ]
    names = [f.split("\n")[0] for f in frames if not f.startswith(":")]
    assert names[-3:] == ["event: reset", "event: error", "event: done"]
    assert OVERLOAD_MESSAGE in frames[-2]
    assert any(f == ": ping\n\n" for f in frames)  # heartbeats while the model stalled
    state = await graph.aget_state({"configurable": {"thread_id": "t3"}})
    assert not any(m.type == "ai" for m in state.values.get("messages", []))


# A client disconnect (the response task is cancelled) stops the in-flight model call.
async def test_disconnect_cancels_model_call() -> None:
    primary = SlowModel(script=iter([["SLEEP"]]), delay=5)
    graph = build_graph(primary, [], InMemorySaver(), InMemoryStore(), [], FAST_RETRY)

    async def consume() -> None:
        turn = stream_turn(graph, cast(Any, FakeDb()), ObjectId(USER), "t4", {"messages": []})
        async for _ in turn:
            pass

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert primary.cancelled


# Chat model replaying a script of AIMessages and Exceptions (tool calls survive; no streaming).
class StepModel(BaseChatModel):
    script: Iterator[Any]
    model: str = "step"

    @property
    def _llm_type(self) -> str:
        return "step"

    # Tool binding is irrelevant for scripted replies.
    def bind_tools(self, tools: Any, **kwargs: Any) -> "StepModel":
        return self

    # Raises the next scripted error or returns the next scripted message.
    def _generate(self, messages: Any, stop: Any = None, run_manager: Any = None, **kw: Any) -> Any:
        item = next(self.script)
        if isinstance(item, Exception):
            raise item
        return ChatResult(generations=[ChatGeneration(message=item)])


# Transient model failures around a booking never run the tool early, twice, or skip the confirm.
async def test_confirm_flow_survives_transient_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    _, _, keys = make_graph(monkeypatch, [])
    script = iter([overload(), booking_call(), overload(), AIMessage(content="Pay now")])
    model = StepModel(script=script)
    tools = build_tools(None, None, InMemoryStore())  # type: ignore[arg-type]
    graph = build_graph(model, tools, InMemorySaver(), InMemoryStore(), [], FAST_RETRY)
    names, _, error = await collect(graph, "c1")
    assert "confirm" in names and not error
    assert keys == []  # the retried first step stopped at the confirmation, nothing booked
    state = await graph.aget_state({"configurable": {"thread_id": "c1"}})
    assert state.interrupts
    frames = [
        f
        async for f in stream_turn(
            graph, cast(Any, FakeDb()), ObjectId(USER), "c1", Command(resume={"approved": True})
        )
    ]
    assert "Pay now" in "".join(frames) and "event: error" not in "".join(frames)
    assert keys == ["c1-call1"]  # exactly one booking despite the failure after the tool ran


# Disconnects, early close and an exhausted budget leave no heartbeat or model tasks behind.
async def test_no_leaked_tasks() -> None:
    before = asyncio.all_tasks()

    def turn(thread: str, **kw: Any) -> Any:
        graph = build_graph(
            SlowModel(script=iter([["SLEEP"]]), delay=5), [], InMemorySaver(), InMemoryStore()
        )
        return stream_turn(
            graph, cast(Any, FakeDb()), ObjectId(USER), thread, {"messages": []}, **kw
        )

    async def consume(gen: Any) -> None:
        async for _ in gen:
            pass

    task = asyncio.create_task(consume(turn("l1")))
    await asyncio.sleep(0.1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    gen = turn("l2")
    await anext(gen)  # the thread frame; the turn is now running
    await gen.aclose()
    await consume(turn("l3", turn_timeout=0.1, heartbeat=0.03))
    await asyncio.sleep(0)
    assert asyncio.all_tasks() - before == set()
