import SearchForm from "@/components/SearchForm";
import { FILTERS, type Filters } from "@/lib/filters";
import TripList from "@/components/TripList";
import { card } from "@/components/ui";

// Search results; filters live in the URL query string.
export default async function TripsPage({ searchParams }: PageProps<"/trips">) {
  const sp = await searchParams;
  const q = new URLSearchParams();
  const values: Filters = {};
  for (const k of FILTERS) {
    const v = [sp[k]].flat()[0];
    if (v) {
      q.set(k, v);
      values[k] = v;
    }
  }
  return (
    <div className="space-y-6">
      <h1 className="border-b-2 border-terrace pb-2">Resor</h1>
      <div className={`${card} p-4`}><SearchForm key={q.toString()} values={values} /></div>
      <TripList query={q.toString()} />
    </div>
  );
}
