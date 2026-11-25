"use client";
import Link from "next/link";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, ApiError, errorMessage, streamChat, type ChatEvent, type Confirm } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { btnGhost, btnPrimary } from "./ui";

type Msg = { role: "user" | "assistant"; content: string; tools: string[] };
const KEY = "bortaresan_thread";
const LINK = /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>()]+[^\s<>().,;!?])/g;

// Safe localStorage access (may throw in private mode).
const store = {
  get: () => { try { return localStorage.getItem(KEY); } catch { return null; } },
  set: (v: string | null) => { try { if (v) localStorage.setItem(KEY, v); else localStorage.removeItem(KEY); } catch { /* ignore */ } },
};

// Renders text with http(s) links as anchors (no HTML injection). Always shows the real URL,
// so model-written link labels cannot disguise where a link goes.
function Linkified({ text }: { text: string }) {
  const out: ReactNode[] = [];
  let last = 0;
  for (const m of text.matchAll(LINK)) {
    out.push(text.slice(last, m.index));
    const href = m[2] ?? m[3];
    out.push(<a key={m.index} href={href} target="_blank" rel="noopener noreferrer" className="font-semibold underline">{href}</a>);
    last = m.index + m[0].length;
  }
  out.push(text.slice(last));
  return <>{out}</>;
}

// Floating chat assistant: streaming answers, tool chips, confirm cards, thread restore.
export default function ChatWidget() {
  const { user } = useAuth();
  const [open, setOpen] = useState(false);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [confirm, setConfirm] = useState<Confirm | null>(null);
  const [threadId, setThreadId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [input, setInput] = useState("");
  const bottom = useRef<HTMLDivElement>(null);
  const restored = useRef(false);

  // Restore the stored thread once the user is known.
  useEffect(() => {
    if (!user || restored.current) return;
    restored.current = true;
    const id = store.get();
    if (!id) return;
    api.thread(id).then((t) => {
      setThreadId(t.thread_id);
      setMsgs(t.messages.map((m) => ({ ...m, tools: [] })));
      setConfirm(t.pending_confirm);
    }, (e) => e instanceof ApiError && e.status === 404 && store.set(null));
  }, [user]);

  useEffect(() => bottom.current?.scrollIntoView({ block: "end" }), [msgs, confirm, open]);

  // Updates the last (assistant) message.
  const patchLast = (fn: (m: Msg) => Msg) => setMsgs((ms) => ms.map((m, i) => (i === ms.length - 1 ? fn(m) : m)));

  // Applies one stream event to the UI state.
  const onEvent = (e: ChatEvent) => {
    if (e.event === "thread") { setThreadId(e.data.thread_id); store.set(e.data.thread_id); }
    else if (e.event === "token") patchLast((m) => ({ ...m, content: m.content + e.data.text }));
    else if (e.event === "reset") patchLast((m) => ({ ...m, content: "" }));
    else if (e.event === "tool") patchLast((m) => ({ ...m, tools: [...m.tools, e.data.label] }));
    else if (e.event === "confirm") setConfirm(e.data);
    else if (e.event === "error") patchLast((m) => ({ ...m, content: `${m.content}\n${e.data.detail}`.trim() }));
  };

  // Streams a chat request into a fresh assistant message.
  const run = async (path: "/chat" | "/chat/confirm", body: object) => {
    setBusy(true);
    setMsgs((ms) => [...ms, { role: "assistant", content: "", tools: [] }]);
    try {
      await streamChat(path, body, onEvent);
    } catch (e) {
      patchLast((m) => ({ ...m, content: errorMessage(e) }));
    }
    setBusy(false);
  };

  const send = () => {
    const message = input.trim();
    if (!message || busy) return;
    setInput("");
    setConfirm(null);
    setMsgs((ms) => [...ms, { role: "user", content: message, tools: [] }]);
    run("/chat", { message, ...(threadId && { thread_id: threadId }) });
  };

  const answer = (approved: boolean) => {
    const id = threadId;
    setConfirm(null);
    if (id) run("/chat/confirm", { thread_id: id, approved });
  };

  const reset = () => { store.set(null); setThreadId(null); setMsgs([]); setConfirm(null); };

  return (
    <>
      {!open && (
        <button onClick={() => setOpen(true)} className="fixed bottom-4 right-4 z-40 on-dark rounded-md bg-terrace px-5 py-3 font-semibold text-scarf shadow-lg hover:bg-pitch" aria-label="Öppna chatten">
          Chatta med oss
        </button>
      )}
      {open && (
        <section aria-label="Chatt" className="fixed inset-0 z-50 flex flex-col bg-scarf shadow-2xl sm:inset-auto sm:bottom-4 sm:right-4 sm:h-[36rem] sm:max-h-[calc(100vh-2rem)] sm:w-96 sm:rounded-md sm:border sm:border-terrace">
          <div className="on-dark flex items-center justify-between bg-terrace px-4 py-3 text-scarf">
            <h2 className="font-display text-2xl font-extrabold">Bortaresan-assistenten</h2>
            <div className="flex gap-3 text-sm">
              {user && <button onClick={reset} className="underline">Ny konversation</button>}
              <button onClick={() => setOpen(false)} aria-label="Stäng chatten" className="text-lg leading-none">✕</button>
            </div>
          </div>
          {!user ? (
            <div className="flex flex-1 items-center justify-center p-6 text-center">
              {user === null ? <Link href="/login" onClick={() => setOpen(false)} className={btnPrimary}>Logga in för att chatta</Link> : <p>Laddar…</p>}
            </div>
          ) : (
            <>
              <div className="flex-1 space-y-3 overflow-y-auto p-4 text-sm" aria-live="polite">
                {!msgs.length && <p className="text-muted">Hej {user.name.split(" ")[0]}! Fråga om resor, bokningar eller villkor.</p>}
                {msgs.map((m, i) => (
                  <div key={i} className={m.role === "user" ? "text-right" : ""}>
                    {m.tools.map((t, j) => <span key={j} className="mb-1 mr-1 inline-block rounded-sm border border-line bg-chalk px-2 py-0.5 text-xs text-terrace">{t}</span>)}
                    {(m.content || m.role === "user") && (
                      <p className={`inline-block max-w-[85%] whitespace-pre-wrap break-words rounded-md px-3 py-2 text-left ${m.role === "user" ? "bg-pitch text-scarf" : "bg-chalk border border-line"}`}>
                        {m.role === "user" ? m.content : <Linkified text={m.content} />}
                      </p>
                    )}
                    {busy && !m.content && i === msgs.length - 1 && !m.tools.length && <span className="text-muted">Skriver…</span>}
                  </div>
                ))}
                {confirm && (
                  <div className="space-y-2 rounded-md border border-stub-deep bg-chalk p-3" role="group" aria-label="Bekräfta åtgärd">
                    <p className="font-semibold">{confirm.summary}</p>
                    {confirm.details != null && <pre className="whitespace-pre-wrap break-words text-xs text-muted">{typeof confirm.details === "string" ? confirm.details : JSON.stringify(confirm.details, null, 2)}</pre>}
                    <div className="flex gap-2">
                      <button onClick={() => answer(true)} disabled={busy} className={btnPrimary}>Bekräfta</button>
                      <button onClick={() => answer(false)} disabled={busy} className={btnGhost}>Avbryt</button>
                    </div>
                  </div>
                )}
                <div ref={bottom} />
              </div>
              <form onSubmit={(e) => { e.preventDefault(); send(); }} className="flex gap-2 border-t border-line p-3">
                <input value={input} onChange={(e) => setInput(e.target.value)} aria-label="Ditt meddelande" placeholder="Skriv ett meddelande…" maxLength={2000} className="min-w-0 flex-1 rounded-md border border-edge px-3 py-2 text-sm" />
                <button disabled={busy || !input.trim()} className={btnPrimary}>Skicka</button>
              </form>
            </>
          )}
        </section>
      )}
    </>
  );
}
