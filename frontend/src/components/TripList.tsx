"use client";
import { api } from "@/lib/api";
import { useLoad } from "@/lib/useLoad";
import TripCard from "./TripCard";
import { Status } from "./ui";

// Fetches and renders trips for a query string as a fixture list.
export default function TripList({ query = "", limit }: { query?: string; limit?: number }) {
  const q = limit ? `${query}${query ? "&" : ""}limit=${limit}` : query;
  const { data, error, loading } = useLoad(q, () => api.trips(q));
  if (!data) return <Status loading={loading} error={error} />;
  if (!data.length) return <p className="text-muted">Inga resor matchade din sökning. Prova att bredda filtren.</p>;
  return (
    <ul className="space-y-4">
      {data.map((t) => (
        <li key={t.id}><TripCard trip={t} /></li>
      ))}
    </ul>
  );
}
