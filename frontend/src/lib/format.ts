// Swedish formatting helpers (Europe/Stockholm) and redirect validation.

const TZ = "Europe/Stockholm";
const dt = (o: Intl.DateTimeFormatOptions) => new Intl.DateTimeFormat("sv-SE", { timeZone: TZ, ...o });
const dateTime = dt({ weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const dateLong = dt({ weekday: "long", day: "numeric", month: "long", year: "numeric" });
const time = dt({ hour: "2-digit", minute: "2-digit" });
const day = dt({ day: "numeric" });
const month = dt({ month: "short" });
const weekday = dt({ weekday: "long" });
const stamp = dt({ dateStyle: "medium", timeStyle: "short" });

export const formatPrice = (n: number) => `${new Intl.NumberFormat("sv-SE").format(n).replace(/\s/g, " ")} kr`;
export const formatDateTime = (iso: string) => dateTime.format(new Date(iso));
export const formatDate = (iso: string) => dateLong.format(new Date(iso));
export const formatTime = (iso: string) => time.format(new Date(iso));
// Date split for the fixture-list date block (month without trailing dot).
export const dateParts = (iso: string) => {
  const d = new Date(iso);
  return { day: day.format(d), month: month.format(d).replace(".", ""), weekday: weekday.format(d) };
};
export const formatStamp = (iso: string) => stamp.format(new Date(iso));
export const formatDuration = (min: number) => `${Math.floor(min / 60)} h ${min % 60} min`;

// Only allows same-site relative paths, preventing open redirects.
export function safeNext(next?: string | null, fallback = "/"): string {
  return next && /^\/(?![/\\])[^\s]*$/.test(next) ? next : fallback;
}
