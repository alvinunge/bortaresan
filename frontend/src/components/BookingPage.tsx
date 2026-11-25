"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatPrice, formatStamp } from "@/lib/format";
import { useLoad } from "@/lib/useLoad";
import { canCancel, CancelButton } from "./BookingList";
import { Alert, btnPrimary, card, Status, StatusBadge } from "./ui";

const POLL_MS = 2000;
const POLL_MAX = 15;

// Booking status page; after Stripe success it polls until the webhook marks it paid.
export default function BookingPage({ id, result }: { id: string; result?: string }) {
  const { user } = useAuth();
  const { data: b, error, loading, reload, setData } = useLoad(user ? id : null, () => api.booking(id));
  const { data: trip } = useLoad(b?.trip_id ?? null, () => api.trip(b!.trip_id));
  const [tries, setTries] = useState(0);
  const polling = result === "success" && b?.status === "pending" && tries < POLL_MAX;
  useEffect(() => {
    if (!polling) return;
    const t = setTimeout(() => {
      setTries((n) => n + 1);
      reload();
    }, POLL_MS);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [polling, b]);

  if (user === null) return <Link className="underline" href={`/login?next=${encodeURIComponent(`/bookings/${id}`)}`}>Logga in för att se din bokning</Link>;
  if (!b) return <Status loading={loading || user === undefined} error={error} />;
  return (
    <div className="mx-auto max-w-2xl space-y-5">
      <h1 className="text-5xl">Din bokning</h1>
      {result === "success" && b.status === "paid" && <Alert kind="ok">Tack! Din betalning är bekräftad.</Alert>}
      {polling && <Alert kind="ok">Bekräftar betalning…</Alert>}
      {result === "success" && b.status === "pending" && !polling && <Alert>Betalningen är inte bekräftad än. Ladda om sidan om en stund.</Alert>}
      {result === "cancelled" && b.status === "pending" && <Alert>Betalningen avbröts. Du kan betala nedan.</Alert>}
      <section className={`${card} space-y-2 p-5`}>
        <p className="flex items-center justify-between"><span className="font-semibold">Status</span><StatusBadge status={b.status} /></p>
        {trip && <p><Link className="font-semibold text-terrace underline" href={`/trips/${trip.id}`}>Hammarby – {trip.opponent}</Link></p>}
        <p>{b.travelers} resenär(er) · totalt {formatPrice(b.total_sek)}</p>
        <p className="text-sm text-muted">Skapad {formatStamp(b.created_at)}{b.paid_at && ` · Betald ${formatStamp(b.paid_at)}`}{b.cancelled_at && ` · Avbokad ${formatStamp(b.cancelled_at)}`}{b.refunded_at && ` · Återbetald ${formatStamp(b.refunded_at)}`}</p>
        {b.status === "pending" && <p className="text-sm text-muted">Reservationen gäller till {formatStamp(b.expires_at)}.</p>}
        <div className="flex flex-wrap gap-2 pt-2">
          {b.status === "pending" && b.checkout_url && <a href={b.checkout_url} className={btnPrimary}>Betala nu</a>}
          {canCancel(b) && <CancelButton booking={b} onDone={setData} />}
        </div>
      </section>
    </div>
  );
}
