from typing import Any

from langchain_core.messages import AIMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.agent.graph import build_graph
from app.agent.tools import build_tools
from tests.conftest import book
from tests.fakes import FakeEmbeddings, FakeModel


# A scripted graph over the real database and services.
def graph_for(db: Any, store: Any, replies: list[AIMessage]) -> Any:
    tools = build_tools(db, FakeEmbeddings(), store)
    return build_graph(FakeModel(messages=iter(replies)), tools, InMemorySaver(), store)


def call(name: str, args: dict[str, Any], cid: str = "c1") -> AIMessage:
    return AIMessage(content="ok", tool_calls=[{"name": name, "args": args, "id": cid}])


# create_booking books for the session user even if the model passes a different user_id.
async def test_booking_uses_session_user(
    alice: Any, bob: Any, trip: dict[str, Any], db: Any, wired_app: Any
):
    args = {"trip_id": str(trip["_id"]), "travelers": 2, "user_id": bob[1]["id"]}
    g = graph_for(
        db, wired_app.state.store, [call("create_booking", args), AIMessage(content="Klart")]
    )
    cfg: Any = {"configurable": {"thread_id": "t1", "user_id": alice[1]["id"]}}
    await g.ainvoke({"messages": [("user", "boka")]}, cfg)
    pending = (await g.aget_state(cfg)).interrupts[0].value
    assert pending["summary"].startswith("Boka Malmö FF (borta), 2 resenär(er)")
    assert await db.bookings.count_documents({}) == 0
    await g.ainvoke(Command(resume={"approved": True}), cfg)
    assert len((await alice[0].get("/bookings")).json()) == 1
    assert (await bob[0].get("/bookings")).json() == []


# Cancelling another user's booking fails before any confirmation is requested.
async def test_cancel_other_users_booking(
    alice: Any, bob: Any, trip: dict[str, Any], db: Any, wired_app: Any
):
    b = (await book(alice[0], trip["_id"])).json()
    g = graph_for(
        db,
        wired_app.state.store,
        [call("cancel_booking", {"booking_id": b["id"]}), AIMessage(content="Nej")],
    )
    cfg: Any = {"configurable": {"thread_id": "t2", "user_id": bob[1]["id"]}}
    out = await g.ainvoke({"messages": [("user", "avboka")]}, cfg)
    assert not (await g.aget_state(cfg)).interrupts
    assert "not found" in out["messages"][-2].content.lower()
    assert (await alice[0].get(f"/bookings/{b['id']}")).json()["status"] == "pending"


# Cancel confirms in Swedish, then cancels the user's own booking; decline leaves it intact.
async def test_cancel_own_booking(alice: Any, trip: dict[str, Any], db: Any, wired_app: Any):
    b = (await book(alice[0], trip["_id"], 2)).json()
    cfg: Any = {"configurable": {"thread_id": "t3", "user_id": alice[1]["id"]}}
    g = graph_for(
        db,
        wired_app.state.store,
        [call("cancel_booking", {"booking_id": b["id"]}), AIMessage(content="x")],
    )
    await g.ainvoke({"messages": [("user", "avboka")]}, cfg)
    summary = (await g.aget_state(cfg)).interrupts[0].value["summary"]
    assert summary.startswith("Avboka Malmö FF (borta), 2 resenär(er)") and "obetald" in summary
    await g.ainvoke(Command(resume={"approved": False}), cfg)
    assert (await alice[0].get(f"/bookings/{b['id']}")).json()["status"] == "pending"
    cfg2: Any = {"configurable": {"thread_id": "t4", "user_id": alice[1]["id"]}}
    g2 = graph_for(
        db,
        wired_app.state.store,
        [call("cancel_booking", {"booking_id": b["id"]}), AIMessage(content="x")],
    )
    await g2.ainvoke({"messages": [("user", "avboka")]}, cfg2)
    await g2.ainvoke(Command(resume={"approved": True}), cfg2)
    assert (await alice[0].get(f"/bookings/{b['id']}")).json()["status"] == "cancelled"


# Several tool calls in one model reply are cut to one, and bad traveler counts fail pre-confirm.
async def test_single_action_and_validation(
    alice: Any, trip: dict[str, Any], db: Any, wired_app: Any
):
    t = str(trip["_id"])
    two = AIMessage(
        content="ok",
        tool_calls=[
            {"name": "create_booking", "args": {"trip_id": t, "travelers": 1}, "id": "a"},
            {"name": "create_booking", "args": {"trip_id": t, "travelers": 1}, "id": "b"},
        ],
    )
    cfg: Any = {"configurable": {"thread_id": "t5", "user_id": alice[1]["id"]}}
    g = graph_for(db, wired_app.state.store, [two, AIMessage(content="x")])
    await g.ainvoke({"messages": [("user", "boka")]}, cfg)
    assert len((await g.aget_state(cfg)).interrupts) == 1
    bad = call("create_booking", {"trip_id": t, "travelers": -3})
    cfg2: Any = {"configurable": {"thread_id": "t6", "user_id": alice[1]["id"]}}
    g2 = graph_for(db, wired_app.state.store, [bad, AIMessage(content="x")])
    out = await g2.ainvoke({"messages": [("user", "boka")]}, cfg2)
    assert not (await g2.aget_state(cfg2)).interrupts and "Travelers" in out["messages"][-2].content


# get_my_bookings lists only the session user's bookings; memories land in that user's namespace.
async def test_read_tools_scoped(
    alice: Any, bob: Any, trip: dict[str, Any], db: Any, wired_app: Any
):
    await book(alice[0], trip["_id"])
    store = wired_app.state.store
    replies = [call("get_my_bookings", {}, "x"), AIMessage(content="d")]
    g = graph_for(db, store, replies)
    cfg: Any = {"configurable": {"thread_id": "t7", "user_id": bob[1]["id"]}}
    out = await g.ainvoke({"messages": [("user", "mina")]}, cfg)
    assert out["messages"][-2].content == "[]"
    g = graph_for(
        db, store, [call("save_user_memory", {"fact": "Likes ARN"}), AIMessage(content="d")]
    )
    await g.ainvoke(
        {"messages": [("user", "x")]},
        {"configurable": {"thread_id": "t8", "user_id": bob[1]["id"]}},
    )
    assert len(await store.asearch(("memories", bob[1]["id"]))) == 1
    assert await store.asearch(("memories", alice[1]["id"])) == []
