// Typed API client for the FastAPI backend (same-origin /api via Next.js rewrite).

export type User = { id: string; email: string; name: string; home_airport: string | null; created_at: string };
export type Leg = { flight_no: string; departs: string; arrives: string; minutes: number };
export type Trip = {
  id: string; opponent: string; competition: string; venue: string; city: string; kickoff: string;
  departure_airport: string; destination_airport: string; outbound: Leg; return: Leg;
  hotel: { name: string; nights: number; city: string };
  price_sek: number; seats_total: number; seats_available: number; includes: string[];
};
export type BookingStatus = "pending" | "paid" | "cancelled" | "refunded";
export type Booking = {
  id: string; user_id: string; trip_id: string; travelers: number; total_sek: number; status: BookingStatus;
  idempotency_key: string; created_at: string; expires_at: string; stripe_session_id?: string | null;
  trip: { id: string; opponent: string; kickoff: string } | null;
  checkout_url?: string | null; paid_at?: string | null; cancelled_at?: string | null; refunded_at?: string | null;
};
export type Confirm = { action: "create_booking" | "cancel_booking"; summary: string; details: unknown };
export type ChatMessage = { role: "user" | "assistant"; content: string };
export type ThreadSummary = { thread_id: string; title: string; updated_at: string };
export type ThreadDetail = { thread_id: string; messages: ChatMessage[]; pending_confirm: Confirm | null };
export type Memory = { id: string; text: string; updated_at: string };
export type ChatEvent =
  | { event: "thread"; data: { thread_id: string } }
  | { event: "token"; data: { text: string } }
  | { event: "reset"; data: Record<string, never> }
  | { event: "tool"; data: { name: string; label: string } }
  | { event: "confirm"; data: Confirm }
  | { event: "error"; data: { detail: string } }
  | { event: "done"; data: Record<string, never> };

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

// Human-readable message for any thrown value.
export const errorMessage = (e: unknown) => (e instanceof Error ? e.message : "Något gick fel");

// Sends a request with cookies and throws ApiError({detail}) on non-2xx.
async function send(path: string, init: RequestInit & { json?: unknown } = {}): Promise<Response> {
  const { json, headers, ...rest } = init;
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      ...rest,
      credentials: "include",
      headers: { ...(json !== undefined && { "Content-Type": "application/json" }), ...headers },
      body: json !== undefined ? JSON.stringify(json) : rest.body,
    });
  } catch {
    throw new ApiError(0, "Kunde inte nå servern. Försök igen.");
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const detail = body?.detail;
    throw new ApiError(res.status, typeof detail === "string" ? detail : `Fel ${res.status}`);
  }
  return res;
}

// JSON request returning the parsed body (undefined for 204).
async function request<T>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const res = await send(path, init);
  return (res.status === 204 ? undefined : await res.json()) as T;
}

const post = <T>(path: string, json?: unknown, headers?: HeadersInit) =>
  request<T>(path, { method: "POST", json: json ?? undefined, headers });
const del = (path: string) => request<void>(path, { method: "DELETE" });

// Reads an SSE response, parsing events robustly across chunk boundaries.
async function readStream(res: Response, onEvent: (e: ChatEvent) => void) {
  const reader = res.body?.getReader();
  if (!reader) throw new ApiError(0, "Ingen ström från servern");
  const decoder = new TextDecoder();
  let buf = "";
  const flush = (block: string) => {
    let event = "message";
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
    }
    if (!data.length) return;
    try {
      onEvent({ event, data: JSON.parse(data.join("\n")) } as ChatEvent);
    } catch {
      /* ignore malformed event */
    }
  };
  for (;;) {
    const { done, value } = await reader.read();
    buf += decoder.decode(value, { stream: !done }).replace(/\r\n/g, "\n");
    const blocks = buf.split("\n\n");
    buf = blocks.pop() ?? "";
    blocks.forEach(flush);
    if (done) break;
  }
  if (buf.trim()) flush(buf);
}

// Starts a chat stream (POST) and feeds parsed events to the callback.
export async function streamChat(path: "/chat" | "/chat/confirm", body: unknown, onEvent: (e: ChatEvent) => void) {
  await readStream(await send(path, { method: "POST", json: body, headers: { Accept: "text/event-stream" } }), onEvent);
}

export const api = {
  me: () => request<User>("/me"),
  signup: (b: { email: string; password: string; name: string; home_airport?: string }) => post<User>("/auth/signup", b),
  login: (b: { email: string; password: string }) => post<User>("/auth/login", b),
  logout: () => post<void>("/auth/logout"),
  updateMe: (b: { name?: string; home_airport?: string | null }) => request<User>("/me", { method: "PATCH", json: b }),
  changePassword: (b: { current_password: string; new_password: string }) => post<void>("/me/password", b),
  trips: (query = "") => request<Trip[]>(`/trips${query ? `?${query}` : ""}`),
  trip: (id: string) => request<Trip>(`/trips/${encodeURIComponent(id)}`),
  book: (b: { trip_id: string; travelers: number }, key: string) => post<Booking>("/bookings", b, { "Idempotency-Key": key }),
  bookings: () => request<Booking[]>("/bookings"),
  booking: (id: string) => request<Booking>(`/bookings/${encodeURIComponent(id)}`),
  cancelBooking: (id: string) => post<Booking>(`/bookings/${encodeURIComponent(id)}/cancel`),
  threads: () => request<ThreadSummary[]>("/chat/threads"),
  thread: (id: string) => request<ThreadDetail>(`/chat/threads/${encodeURIComponent(id)}`),
  deleteThread: (id: string) => del(`/chat/threads/${encodeURIComponent(id)}`),
  memories: () => request<Memory[]>("/me/memories"),
  deleteMemory: (id: string) => del(`/me/memories/${encodeURIComponent(id)}`),
  deleteMemories: () => del("/me/memories"),
};
