import Link from "next/link";
import type { Trip } from "@/lib/api";
import { dateParts, formatTime } from "@/lib/format";
import { card, Price, Tag } from "./ui";

// Fixture-list row: date block, opponent and venue, ticket stub with price. The whole row links to the trip.
export default function TripCard({ trip }: { trip: Trip }) {
  const { day, month, weekday } = dateParts(trip.kickoff);
  const left = trip.seats_available;
  return (
    <Link href={`/trips/${trip.id}`} className={`${card} ticket group grid grid-cols-[4.5rem_1fr] hover:border-pitch sm:grid-cols-[6rem_1fr_13rem]`}>
      <div className="flex flex-col items-center justify-center bg-terrace px-2 py-4 text-center text-scarf">
        <span className="font-display text-5xl font-black leading-none sm:text-6xl">{day}</span>
        <span className="font-display text-xl font-bold leading-tight sm:text-2xl">{month}</span>
        <span className="text-sm text-scarf/80">{weekday}</span>
      </div>
      <div className="min-w-0 space-y-1.5 p-4 sm:p-5">
        <Tag>{trip.competition}</Tag>
        <h3 className="font-display text-3xl font-extrabold leading-none sm:text-4xl">{trip.opponent}</h3>
        <p className="text-base">{trip.venue}, {trip.city}</p>
        <p className="text-sm text-muted">Avspark {formatTime(trip.kickoff)}, avresa från {trip.departure_airport}</p>
      </div>
      <div className="perf perf-side col-span-2 flex items-center justify-between gap-3 bg-stub px-4 py-3 text-terrace sm:col-span-1 sm:flex-col sm:items-start sm:justify-center sm:gap-1 sm:px-6">
        <p className="leading-tight"><Price sek={trip.price_sek} size="text-4xl" /><span className="block text-sm">per person</span></p>
        <p className={`text-sm ${left === 0 ? "font-semibold text-red-800" : left < 10 ? "font-semibold text-warn" : "text-terrace/80"}`}>
          {left === 0 ? "Slutsålt" : `${left} platser kvar`}
        </p>
      </div>
    </Link>
  );
}
