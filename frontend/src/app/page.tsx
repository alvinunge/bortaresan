import Link from "next/link";
import SearchForm from "@/components/SearchForm";
import TripList from "@/components/TripList";
import { card } from "@/components/ui";

// Landing page: banner hero with scarf stripes and search, then the fixture list.
export default function Home() {
  return (
    <div className="space-y-14">
      <section className="relative overflow-hidden bg-pitch text-scarf">
        <div className="scarf h-10 md:absolute md:inset-y-0 md:right-0 md:h-auto md:w-[28%]" aria-hidden="true" />
        <div className="relative px-5 pb-6 pt-6 sm:px-10 sm:pb-10 sm:pt-10 md:pr-[30%]">
          <h1 className="font-display text-[length:var(--text-display)] font-black uppercase leading-[1.04] tracking-tight">
            <span className="block">Borta</span>
            <span className="block">är vi</span>
            <span className="block">alltid</span>
            <span className="block">hemma</span>
          </h1>
          <p className="mt-5 max-w-md text-lg text-scarf/90">Flyg, hotell och matchbiljett i ett paket till Hammarbys bortamatcher.</p>
        </div>
        <div className="relative px-5 pb-6 sm:px-10 sm:pb-10">
          <div className={`${card} p-4 text-terrace sm:p-5`}>
            <SearchForm />
          </div>
        </div>
      </section>
      <section aria-labelledby="kommande">
        <div className="mb-5 flex items-baseline justify-between gap-4 border-b-2 border-terrace pb-2">
          <h2 id="kommande">Spelschema 2027</h2>
          <Link href="/trips" className="font-semibold text-pitch underline underline-offset-4">Visa alla</Link>
        </div>
        <TripList limit={6} />
      </section>
    </div>
  );
}
