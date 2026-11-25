"use client";
import Link from "next/link";
import { useState } from "react";
import { api, errorMessage, type Leg, type Trip } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatDate, formatDateTime, formatDuration, formatPrice, formatTime } from "@/lib/format";
import { useLoad } from "@/lib/useLoad";
import { Alert, btnPrimary, btnStub, input, Price, Status, Tag } from "./ui";

// One flight leg: large departure and arrival times with airports, duration and flight number beneath.
function Flight({ title, from, to, leg }: { title: string; from: string; to: string; leg: Leg }) {
  const end = (code: string, iso: string) => (
    <div>
      <p className="font-display text-5xl font-extrabold leading-none">{formatTime(iso)}</p>
      <p className="mt-1 font-semibold">{code}</p>
    </div>
  );
  return (
    <div className="py-4">
      <h3 className="font-semibold">{title}<span className="font-normal text-muted"> {formatDateTime(leg.departs)}</span></h3>
      <div className="mt-2 flex items-center gap-4">
        {end(from, leg.departs)}
        <div className="flex-1 text-center text-sm text-muted">
          <div className="h-0.5 bg-terrace" aria-hidden="true" />
          <p className="mt-1">{formatDuration(leg.minutes)}, flyg {leg.flight_no}</p>
        </div>
        {end(to, leg.arrives)}
      </div>
    </div>
  );
}

// Booking box: traveler selector and "Boka och betala" (one idempotency key per attempt).
function BookBox({ trip }: { trip: Trip }) {
  const { user } = useAuth();
  const [attempt, setAttempt] = useState({ travelers: 1, key: crypto.randomUUID() });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const max = Math.min(6, trip.seats_available);
  const book = async () => {
    setBusy(true);
    setError("");
    try {
      const b = await api.book({ trip_id: trip.id, travelers: attempt.travelers }, attempt.key);
      if (!b.checkout_url) throw new Error("Ingen betalningslänk mottogs");
      window.location.assign(b.checkout_url);
    } catch (e) {
      setError(errorMessage(e));
      setBusy(false);
    }
  };
  return (
    <aside className="ticket self-start lg:sticky lg:top-4" aria-label="Biljett">
      <div className="space-y-3 p-5">
        <h2 className="text-2xl">Matchbiljett</h2>
        <p className="text-muted">Hammarby borta mot {trip.opponent}</p>
        <p className="bg-stub px-3 py-2 text-terrace"><Price sek={trip.price_sek} size="text-5xl" /><span className="block text-sm">per person</span></p>
      </div>
      <div className="perf space-y-4 p-5">
        {max === 0 ? <Alert>Den här resan är slutsåld.</Alert> : (
          <>
            <label className="block text-sm font-semibold">
              Antal resenärer
              <select value={attempt.travelers} onChange={(e) => setAttempt({ travelers: +e.target.value, key: crypto.randomUUID() })} className={`${input} mt-1 font-normal`}>
                {Array.from({ length: max }, (_, i) => <option key={i + 1} value={i + 1}>{i + 1}</option>)}
              </select>
            </label>
            <p className="flex items-baseline justify-between font-semibold"><span>Totalt</span><span className="font-display text-3xl font-extrabold">{formatPrice(trip.price_sek * attempt.travelers)}</span></p>
            {user === null ? (
              <Link href={`/login?next=${encodeURIComponent(`/trips/${trip.id}`)}`} className={`${btnPrimary} w-full`}>Logga in för att boka</Link>
            ) : (
              <button onClick={book} disabled={busy || !user} className={`${btnStub} w-full py-3 text-lg`}>{busy ? "Skickar vidare…" : "Boka och betala"}</button>
            )}
          </>
        )}
        {error && <Alert>{error}</Alert>}
        <p className="text-sm text-muted">Du betalar säkert hos Stripe (testläge).</p>
      </div>
    </aside>
  );
}

// Full trip details page content.
export default function TripDetail({ id }: { id: string }) {
  const { data: t, error, loading } = useLoad(id, () => api.trip(id));
  if (!t) return <Status loading={loading} error={error} />;
  const left = t.seats_available;
  return (
    <div className="grid gap-10 lg:grid-cols-[1fr_22rem]">
      <div className="space-y-8">
        <header className="space-y-3">
          <Tag>{t.competition}</Tag>
          <h1>Hammarby – {t.opponent}</h1>
          <dl className="grid gap-x-8 gap-y-1 sm:grid-cols-2">
            <div><dt className="text-sm text-muted">Avspark</dt><dd className="font-semibold">{formatDate(t.kickoff)}, {formatTime(t.kickoff)}</dd></div>
            <div><dt className="text-sm text-muted">Arena</dt><dd className="font-semibold">{t.venue}, {t.city}</dd></div>
          </dl>
        </header>
        <section className="border-t-2 border-terrace pt-3">
          <h2>Flyg</h2>
          <div className="divide-y divide-line">
            <Flight title="Utresa" from={t.departure_airport} to={t.destination_airport} leg={t.outbound} />
            <Flight title="Hemresa" from={t.destination_airport} to={t.departure_airport} leg={t.return} />
          </div>
        </section>
        <section className="border-t-2 border-terrace pt-3">
          <h2>Hotell</h2>
          <div className="mt-3 flex items-center gap-5 bg-scarf p-4 border border-line">
            <p className="text-center font-display font-extrabold leading-none"><span className="block text-5xl">{t.hotel.nights}</span><span className="text-xl">{t.hotel.nights === 1 ? "natt" : "nätter"}</span></p>
            <p><span className="block text-lg font-semibold">{t.hotel.name}</span><span className="text-muted">{t.hotel.city}</span></p>
          </div>
        </section>
        <section className="border-t-2 border-terrace pt-3">
          <h2>Det här ingår</h2>
          <ul className="mt-3 space-y-1">{t.includes.map((i) => <li key={i} className="flex gap-2"><span aria-hidden="true" className="font-bold text-pitch">✓</span>{i}</li>)}</ul>
          <p className={`mt-3 text-sm ${left < 10 ? "font-semibold text-warn" : "text-muted"}`}>{left} av {t.seats_total} platser kvar</p>
        </section>
      </div>
      <BookBox trip={t} />
    </div>
  );
}
