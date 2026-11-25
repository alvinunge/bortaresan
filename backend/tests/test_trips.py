from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx


# Filters: opponent (case-insensitive substring), airport, price and kickoff range.
async def test_search_filters(new_client: Callable[[], httpx.AsyncClient], make_trip: Any):
    await make_trip(opponent="Malmö FF", price_sek=2000)
    await make_trip(
        opponent="AIK",
        departure_airport="GOT",
        price_sek=4000,
        kickoff=datetime(2027, 8, 1, tzinfo=UTC),
    )
    c = new_client()

    async def names(**params: Any) -> list[str]:
        res = await c.get("/trips", params=params)
        assert res.status_code == 200
        return [t["opponent"] for t in res.json()]

    assert await names() == ["Malmö FF", "AIK"]
    assert await names(opponent="malm") == ["Malmö FF"]
    assert await names(departure_airport="got") == ["AIK"]
    assert await names(max_price=2500) == ["Malmö FF"]
    assert await names(date_from="2027-07-01T00:00:00Z") == ["AIK"]
    assert await names(date_to="2027-07-01T00:00:00Z") == ["Malmö FF"]
    assert (await c.get("/trips", params={"limit": 0})).status_code == 422


# Regex metacharacters and Mongo operators in the opponent filter are treated as plain text.
async def test_search_injection(new_client: Callable[[], httpx.AsyncClient], make_trip: Any):
    await make_trip(opponent="A.B United")
    await make_trip(opponent="AxB Rovers", departure_airport="GOT")
    c = new_client()
    found = (await c.get("/trips", params={"opponent": "A.B"})).json()
    assert [t["opponent"] for t in found] == ["A.B United"]
    for evil in (".*", "^", "(a+)+$", "|", "[a-z]+", '{"$ne": ""}'):
        assert (await c.get("/trips", params={"opponent": evil})).json() == [], evil
    # Operator-style query keys are not recognized parameters, so they cannot widen or alter it.
    res = await c.get("/trips?opponent[$ne]=zzz&departure_airport[$ne]=XXX")
    assert res.status_code == 200 and len(res.json()) == 2
    assert (await c.get("/trips/not-an-id")).status_code == 404
    assert (await c.get("/trips/" + "0" * 24)).status_code == 404
