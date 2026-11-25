import type { InputHTMLAttributes, ReactNode } from "react";
import type { BookingStatus } from "@/lib/api";
import { formatPrice } from "@/lib/format";

export const btn = "inline-flex items-center justify-center rounded-md px-4 py-2.5 text-base font-semibold transition-colors disabled:opacity-60 disabled:cursor-not-allowed";
export const btnPrimary = `${btn} bg-pitch text-scarf hover:bg-terrace`;
export const btnStub = `${btn} bg-stub text-terrace hover:bg-stub-deep`;
export const btnGhost = `${btn} border border-pitch/50 text-pitch hover:bg-chalk`;
export const btnDanger = `${btn} border border-red-300 text-red-700 hover:bg-red-50`;
export const card = "rounded-md border border-line bg-scarf";
export const input = "w-full rounded-md border border-edge bg-scarf px-3 py-2.5 text-base";

// Sentence-case competition tag.
export function Tag({ children }: { children: ReactNode }) {
  return <span className="inline-block rounded-sm border border-pitch/40 px-2 py-0.5 text-sm font-medium text-pitch">{children}</span>;
}

// Price per person in the display face on a stub-yellow field.
export function Price({ sek, size = "text-4xl" }: { sek: number; size?: string }) {
  return <span className={`font-display font-black leading-none ${size}`}>{formatPrice(sek)}</span>;
}

// Labelled input field.
export function Field({ label, ...props }: { label: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="block text-sm font-semibold text-terrace">
      {label}
      <input {...props} className={`${input} mt-1 font-normal`} />
    </label>
  );
}

// Error / success message region.
export function Alert({ children, kind = "error" }: { children: ReactNode; kind?: "error" | "ok" }) {
  const c = kind === "error" ? "border-red-200 bg-red-50 text-red-800" : "border-pitch/30 bg-chalk text-pitch";
  return (
    <p role={kind === "error" ? "alert" : "status"} className={`rounded-md border px-3 py-2 text-sm ${c}`}>
      {children}
    </p>
  );
}

// Loading / error placeholder for fetched content.
export function Status({ loading, error }: { loading: boolean; error?: string }) {
  if (error) return <Alert>{error}</Alert>;
  return loading ? <p className="text-sm text-muted" role="status">Laddar…</p> : null;
}

const STATUS: Record<BookingStatus, [string, string]> = {
  pending: ["Väntar på betalning", "bg-stub/30 text-terrace"],
  paid: ["Betald", "bg-pitch text-scarf"],
  cancelled: ["Avbokad", "bg-zinc-200 text-terrace"],
  refunded: ["Återbetald", "bg-sky-100 text-sky-900"],
};

// Colored booking status pill.
export function StatusBadge({ status }: { status: BookingStatus }) {
  const [text, cls] = STATUS[status];
  return <span className={`rounded-full px-2.5 py-0.5 text-xs font-semibold ${cls}`}>{text}</span>;
}
