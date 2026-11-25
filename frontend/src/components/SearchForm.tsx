"use client";
import { useRouter } from "next/navigation";
import { btnPrimary, Field, input } from "./ui";
import { FILTERS, type Filters } from "@/lib/filters";

// Trip search form; navigates to /trips with non-empty filters in the query string.
export default function SearchForm({ values = {} }: { values?: Filters }) {
  const router = useRouter();
  return (
    <form
      className="grid gap-3 sm:grid-cols-2 lg:grid-cols-6"
      onSubmit={(e) => {
        e.preventDefault();
        const fd = new FormData(e.currentTarget);
        const q = new URLSearchParams();
        for (const k of FILTERS) {
          const v = String(fd.get(k) ?? "").trim();
          if (v) q.set(k, v);
        }
        router.push(`/trips${q.size ? `?${q}` : ""}`);
      }}
    >
      <div className="lg:col-span-2">
        <Field label="Motståndare" name="opponent" defaultValue={values.opponent} placeholder="t.ex. Djurgården" />
      </div>
      <label className="block text-sm font-semibold text-terrace">
        Avreseflygplats
        <select name="departure_airport" defaultValue={values.departure_airport ?? ""} className={`${input} mt-1 font-normal`}>
          <option value="">Alla</option>
          <option value="ARN">Stockholm Arlanda (ARN)</option>
          <option value="BMA">Stockholm Bromma (BMA)</option>
        </select>
      </label>
      <Field label="Datum från" type="date" name="date_from" defaultValue={values.date_from} />
      <Field label="Datum till" type="date" name="date_to" defaultValue={values.date_to} />
      <Field label="Maxpris (kr)" type="number" min={0} step={100} name="max_price" defaultValue={values.max_price} />
      <button className={`${btnPrimary} sm:col-span-2 lg:col-span-6 lg:justify-self-end`}>Sök resor</button>
    </form>
  );
}
