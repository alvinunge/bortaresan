"""Idempotently seeds fictional 2027 away-trip packages. Run: uv run python -m scripts.seed_trips"""

import asyncio
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from app.config import get_settings
from app.db import create_client, ensure_indexes

TZ = ZoneInfo("Europe/Stockholm")

# (opponent, competition, venue, city, dest airport, kickoff local, from airport, hotel,
#  price SEK per person, seats, flight minutes, nights)
TRIPS = [
    (
        "Malmö FF",
        "Allsvenskan",
        "Eleda Stadion",
        "Malmö",
        "CPH",
        "2027-04-11 17:30",
        "ARN",
        "Hotel Fiction Malmö Central",
        3490,
        40,
        85,
        2,
    ),
    (
        "IFK Göteborg",
        "Allsvenskan",
        "Gamla Ullevi",
        "Göteborg",
        "GOT",
        "2027-04-25 15:00",
        "BMA",
        "Fiction Inn Göteborg Kungsport",
        2890,
        36,
        60,
        1,
    ),
    (
        "BK Häcken",
        "Allsvenskan",
        "Bravida Arena",
        "Göteborg",
        "GOT",
        "2027-05-16 16:30",
        "ARN",
        "Hotel Fiction Hisingen",
        2790,
        30,
        60,
        1,
    ),
    (
        "IF Elfsborg",
        "Allsvenskan",
        "Borås Arena",
        "Borås",
        "GOT",
        "2027-06-06 15:00",
        "ARN",
        "Hotel Fiction Borås",
        2690,
        32,
        60,
        1,
    ),
    (
        "IFK Norrköping",
        "Allsvenskan",
        "Platinumcars Arena",
        "Norrköping",
        "NRK",
        "2027-07-04 17:30",
        "BMA",
        "Fiction Hotel Norrköping Centrum",
        2590,
        28,
        75,
        1,
    ),
    (
        "Mjällby AIF",
        "Allsvenskan",
        "Strandvallen",
        "Hällevik",
        "RNB",
        "2027-07-25 15:00",
        "ARN",
        "Fiction Strandhotell Sölvesborg",
        2990,
        24,
        70,
        2,
    ),
    (
        "Halmstads BK",
        "Allsvenskan",
        "Örjans Vall",
        "Halmstad",
        "HAD",
        "2027-08-15 16:30",
        "BMA",
        "Hotel Fiction Halmstad",
        2490,
        30,
        55,
        1,
    ),
    (
        "GAIS",
        "Allsvenskan",
        "Gamla Ullevi",
        "Göteborg",
        "GOT",
        "2027-09-12 15:00",
        "ARN",
        "Fiction Inn Göteborg Avenyn",
        2890,
        34,
        60,
        1,
    ),
    (
        "IFK Göteborg",
        "Allsvenskan",
        "Gamla Ullevi",
        "Göteborg",
        "GOT",
        "2027-10-03 17:30",
        "ARN",
        "Fiction Inn Göteborg Kungsport",
        3090,
        36,
        60,
        1,
    ),
    (
        "Malmö FF",
        "Allsvenskan",
        "Eleda Stadion",
        "Malmö",
        "CPH",
        "2027-10-24 15:00",
        "BMA",
        "Hotel Fiction Malmö Central",
        2290,
        40,
        30,
        2,
    ),
    (
        "SK Rapid Wien",
        "Conference League",
        "Allianz Stadion",
        "Wien",
        "VIE",
        "2027-08-26 21:00",
        "ARN",
        "Fiction Hotel Wien Hütteldorf",
        5490,
        44,
        150,
        2,
    ),
    (
        "Legia Warszawa",
        "Conference League",
        "Marshal Józef Piłsudski Stadium",
        "Warszawa",
        "WAW",
        "2027-09-23 20:00",
        "ARN",
        "Hotel Fiction Warszawa Centrum",
        4890,
        40,
        130,
        2,
    ),
]


# Builds a trip document: flights depart the morning before kickoff day (or same day for 1 night).
def build_trip(row: tuple[Any, ...]) -> dict[str, Any]:
    opp, comp, venue, city, dest, ko, origin, hotel, price, seats, mins, nights = row
    kickoff = datetime.strptime(ko, "%Y-%m-%d %H:%M").replace(tzinfo=TZ)
    out_dep = (kickoff - timedelta(days=nights - 1)).replace(hour=8, minute=15)
    ret_dep = (kickoff + timedelta(days=1)).replace(hour=14, minute=40)
    flight = {"minutes": mins}
    return {
        "opponent": opp,
        "competition": comp,
        "venue": venue,
        "city": city,
        "kickoff": kickoff,
        "departure_airport": origin,
        "destination_airport": dest,
        "outbound": {
            **flight,
            "departs": out_dep,
            "arrives": out_dep + timedelta(minutes=mins),
            "flight_no": f"BR{100 + len(opp)}",
        },
        "return": {
            **flight,
            "departs": ret_dep,
            "arrives": ret_dep + timedelta(minutes=mins),
            "flight_no": f"BR{200 + len(opp)}",
        },
        "hotel": {"name": hotel, "nights": nights, "city": city},
        "price_sek": price,
        "seats_total": seats,
        "includes": [
            "Flyg tur och retur",
            f"{nights} {'hotellnatt' if nights == 1 else 'hotellnätter'}",
            "Matchbiljett",
        ],
    }


# Upserts every trip by (opponent, kickoff, airport) without resetting live seat counts.
async def main() -> None:
    client = create_client()
    db = client[get_settings().mongodb_db]
    await ensure_indexes(db)
    for row in TRIPS:
        trip = build_trip(row)
        key = {k: trip[k] for k in ("opponent", "kickoff", "departure_airport")}
        await db.trips.update_one(
            key,
            {"$set": trip, "$setOnInsert": {"seats_available": trip["seats_total"]}},
            upsert=True,
        )
    print(f"Seeded {len(TRIPS)} trips into {get_settings().mongodb_db}")
    await client.close()


if __name__ == "__main__":
    asyncio.run(main())
