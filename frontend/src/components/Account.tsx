"use client";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { formatStamp } from "@/lib/format";
import { useLoad } from "@/lib/useLoad";
import BookingList from "./BookingList";
import { Alert, btnDanger, btnGhost, btnPrimary, card, Field, Status } from "./ui";

// Runs an async action and returns a result message (shared by the small forms).
function useAction() {
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const run = async (fn: () => Promise<unknown>, ok: string) => {
    try {
      await fn();
      setMsg({ ok: true, text: ok });
    } catch (e) {
      setMsg({ ok: false, text: errorMessage(e) });
    }
  };
  return { msg: msg && <Alert kind={msg.ok ? "ok" : "error"}>{msg.text}</Alert>, run };
}

// Section wrapper.
const Section = ({ title, children }: { title: string; children: React.ReactNode }) => (
  <section className={`${card} space-y-3 p-5`}><h2 className="text-2xl">{title}</h2>{children}</section>
);

// Profile edit form.
function Profile() {
  const { user, setUser } = useAuth();
  const { msg, run } = useAction();
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const airport = String(f.get("home_airport")).trim().toUpperCase();
    run(async () => setUser(await api.updateMe({ name: String(f.get("name")).trim(), home_airport: airport || null })), "Profilen är sparad.");
  };
  return (
    <Section title="Profil">
      <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
        <Field label="Namn" name="name" defaultValue={user?.name} required />
        <Field label="Hemmaflygplats (t.ex. ARN)" name="home_airport" defaultValue={user?.home_airport ?? ""} maxLength={3} pattern="[A-Za-z]{3}" />
        <p className="text-sm text-muted sm:col-span-2">E-post: {user?.email}</p>
        <div className="sm:col-span-2"><button className={btnPrimary}>Spara</button></div>
      </form>
      {msg}
    </Section>
  );
}

// Change password form.
function Password() {
  const { msg, run } = useAction();
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    run(async () => {
      await api.changePassword({ current_password: String(f.get("current")), new_password: String(f.get("next")) });
      form.reset();
    }, "Lösenordet är ändrat.");
  };
  return (
    <Section title="Byt lösenord">
      <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
        <Field label="Nuvarande lösenord" name="current" type="password" required autoComplete="current-password" />
        <Field label="Nytt lösenord (minst 8 tecken)" name="next" type="password" required minLength={8} maxLength={128} autoComplete="new-password" />
        <div className="sm:col-span-2"><button className={btnGhost}>Byt lösenord</button></div>
      </form>
      {msg}
    </Section>
  );
}

// Chat history list with delete.
function Threads() {
  const { data, error, loading, reload } = useLoad("threads", api.threads);
  const { msg, run } = useAction();
  return (
    <Section title="Chatthistorik">
      {!data ? <Status loading={loading} error={error} /> : !data.length ? <p className="text-muted">Inga samtal än.</p> : (
        <ul className="divide-y divide-line">
          {data.map((t) => (
            <li key={t.thread_id} className="flex items-center justify-between gap-3 py-2">
              <span><span className="font-medium">{t.title || "Samtal"}</span> <span className="text-sm text-muted">· {formatStamp(t.updated_at)}</span></span>
              <button className={btnDanger} onClick={() => run(() => api.deleteThread(t.thread_id), "Samtalet är raderat.").then(reload)}>Radera</button>
            </li>
          ))}
        </ul>
      )}
      {msg}
    </Section>
  );
}

// What the assistant remembers, with delete one / all.
function Memories() {
  const { data, error, loading, reload } = useLoad("memories", api.memories);
  const { msg, run } = useAction();
  const del = (fn: () => Promise<void>, ok: string) => run(fn, ok).then(reload);
  return (
    <Section title="Vad assistenten minns om dig">
      {!data ? <Status loading={loading} error={error} /> : !data.length ? <p className="text-muted">Assistenten har inte sparat något om dig.</p> : (
        <>
          <ul className="divide-y divide-line">
            {data.map((m) => (
              <li key={m.id} className="flex items-center justify-between gap-3 py-2">
                <span>{m.text} <span className="text-sm text-muted">· {formatStamp(m.updated_at)}</span></span>
                <button className={btnDanger} onClick={() => del(() => api.deleteMemory(m.id), "Minnet är raderat.")}>Radera</button>
              </li>
            ))}
          </ul>
          <button className={btnDanger} onClick={() => window.confirm("Radera alla minnen?") && del(api.deleteMemories, "Alla minnen är raderade.")}>Radera alla</button>
        </>
      )}
      {msg}
    </Section>
  );
}

// "Mina sidor": profile, password, bookings, chats, memories.
export default function Account() {
  const { user } = useAuth();
  if (user === undefined) return <Status loading />;
  if (user === null) return <Link className="underline" href="/login?next=%2Faccount">Logga in för att se Mina sidor</Link>;
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <h1 className="text-5xl">Mina sidor</h1>
      <Profile />
      <Section title="Mina bokningar"><BookingList /></Section>
      <Threads />
      <Memories />
      <Password />
    </div>
  );
}
