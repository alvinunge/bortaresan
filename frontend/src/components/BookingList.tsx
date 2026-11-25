"use client";
import Link from "next/link";
import { useState } from "react";
import { api, errorMessage, type Booking } from "@/lib/api";
import { formatPrice, formatStamp } from "@/lib/format";
import { useLoad } from "@/lib/useLoad";
import { Alert, btnDanger, card, Status, StatusBadge } from "./ui";

// Cancellation is possible for pending and paid bookings.
export const canCancel = (b: Booking) => b.status === "pending" || b.status === "paid";

// Cancel button with confirmation; reports the updated booking.
export function CancelButton({ booking, onDone }: { booking: Booking; onDone: (b: Booking) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const cancel = async () => {
    if (!window.confirm("Vill du avboka resan?")) return;
    setBusy(true);
    setError("");
    try {
      onDone(await api.cancelBooking(booking.id));
    } catch (e) {
      setError(errorMessage(e));
    }
    setBusy(false);
  };
  return (
    <>
      <button onClick={cancel} disabled={busy} className={btnDanger}>{busy ? "Avbokar…" : "Avboka"}</button>
      {error && <Alert>{error}</Alert>}
    </>
  );
}

// The user's bookings with cancel actions.
export default function BookingList() {
  const { data, error, loading, setData } = useLoad("bookings", api.bookings);
  if (!data) return <Status loading={loading} error={error} />;
  if (!data.length) return <p className="text-muted">Du har inga bokningar än.</p>;
  return (
    <ul className="space-y-3">
      {data.map((b) => (
        <li key={b.id} className={`${card} flex flex-wrap items-center justify-between gap-3 p-4`}>
          <div>
            <Link href={`/bookings/${b.id}`} className="font-semibold text-terrace underline">
              {b.trip ? `Hammarby – ${b.trip.opponent}` : `Bokning ${b.id.slice(-6)}`}
            </Link>
            <p className="text-sm text-muted">{b.trip && `${formatStamp(b.trip.kickoff)} · `}{b.travelers} resenär(er) · {formatPrice(b.total_sek)}</p>
          </div>
          <div className="flex items-center gap-2">
            <StatusBadge status={b.status} />
            {canCancel(b) && <CancelButton booking={b} onDone={(nb) => setData(data.map((x) => (x.id === nb.id ? nb : x)))} />}
          </div>
        </li>
      ))}
    </ul>
  );
}
