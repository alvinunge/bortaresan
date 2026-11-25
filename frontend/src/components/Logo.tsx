import Link from "next/link";

// Original wordmark: scarf-stripe mark and display-face name.
export default function Logo() {
  return (
    <Link href="/" className="flex items-center gap-2 font-display text-3xl font-black uppercase leading-none tracking-wide text-scarf" aria-label="Bortaresan, startsida">
      <span className="scarf !animate-none block h-6 w-6 rounded-sm" style={{ backgroundImage: "repeating-linear-gradient(90deg, #0f5132 0 4px, #fff 4px 8px)" }} aria-hidden="true" />
      Bortaresan
    </Link>
  );
}
