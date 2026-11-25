from typing import Any

from tests.conftest import book


# Bookings are private: other users get 404 on read and cancel, and anonymous gets 401.
async def test_booking_ownership(
    alice: Any, bob: Any, trip: dict[str, Any], db: Any, stripe_fake: Any, new_client: Any
):
    b = (await book(alice[0], trip["_id"])).json()
    bc = bob[0]
    assert (await bc.get(f"/bookings/{b['id']}")).status_code == 404
    assert (await bc.post(f"/bookings/{b['id']}/cancel")).status_code == 404
    assert (await bc.get("/bookings")).json() == []
    assert (await alice[0].get(f"/bookings/{b['id']}")).status_code == 200
    assert (await alice[0].get("/bookings/not-an-id")).status_code == 404
    anon = new_client()
    for res in (
        await anon.get("/bookings"),
        await anon.get(f"/bookings/{b['id']}"),
        await anon.post(f"/bookings/{b['id']}/cancel"),
        await anon.get("/chat/threads"),
        await anon.get("/me/memories"),
    ):
        assert res.status_code == 401
    assert (await alice[0].get(f"/bookings/{b['id']}")).json()["status"] == "pending"


# Chat threads are private: read, delete, continue and confirm all 404 for other users.
async def test_thread_ownership(alice: Any, bob: Any, wired_app: Any):
    from langchain_core.messages import AIMessage

    wired_app.state.model.messages = iter([AIMessage(content="Hej!")])
    res = await alice[0].post("/chat", json={"message": "hello"})
    assert res.status_code == 200 and "event: done" in res.text
    tid = (await alice[0].get("/chat/threads")).json()[0]["thread_id"]
    bc = bob[0]
    assert (await bc.get("/chat/threads")).json() == []
    assert (await bc.get(f"/chat/threads/{tid}")).status_code == 404
    assert (await bc.delete(f"/chat/threads/{tid}")).status_code == 404
    assert (await bc.post("/chat", json={"message": "hi", "thread_id": tid})).status_code == 404
    assert (
        await bc.post("/chat/confirm", json={"thread_id": tid, "approved": True})
    ).status_code == 404
    assert (await alice[0].get(f"/chat/threads/{tid}")).json()["messages"][-1]["content"] == "Hej!"


# Memories are namespaced per user: others cannot list or delete them.
async def test_memory_ownership(alice: Any, bob: Any, wired_app: Any):
    store = wired_app.state.store
    await store.aput(("memories", alice[1]["id"]), "m1", {"text": "Prefers ARN"})
    assert [m["text"] for m in (await alice[0].get("/me/memories")).json()] == ["Prefers ARN"]
    assert (await bob[0].get("/me/memories")).json() == []
    await bob[0].delete("/me/memories/m1")
    await bob[0].delete("/me/memories")
    assert len(await store.asearch(("memories", alice[1]["id"]))) == 1
    await alice[0].delete("/me/memories")
    assert (await alice[0].get("/me/memories")).json() == []
