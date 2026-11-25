"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { api, errorMessage } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { safeNext } from "@/lib/format";
import { Alert, btnPrimary, card, Field } from "./ui";

// Shared login / signup form; redirects to a validated ?next= path afterwards.
export default function AuthForm({ mode, next }: { mode: "login" | "signup"; next?: string }) {
  const { setUser } = useAuth();
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const signup = mode === "signup";
  const suffix = next ? `?next=${encodeURIComponent(safeNext(next))}` : "";

  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const s = (k: string) => String(f.get(k) ?? "").trim();
    setBusy(true);
    setError("");
    try {
      const user = signup
        ? await api.signup({ email: s("email"), password: String(f.get("password")), name: s("name"), home_airport: s("home_airport").toUpperCase() || undefined })
        : await api.login({ email: s("email"), password: String(f.get("password")) });
      setUser(user);
      router.replace(safeNext(next));
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} className={`${card} mx-auto max-w-md space-y-4 p-6`}>
      <h1 className="text-4xl">{signup ? "Skapa konto" : "Logga in"}</h1>
      {signup && <Field label="Namn" name="name" required autoComplete="name" />}
      <Field label="E-post" name="email" type="email" required autoComplete="email" />
      <Field label={signup ? "Lösenord (minst 8 tecken)" : "Lösenord"} name="password" type="password" required minLength={signup ? 8 : undefined} maxLength={128} autoComplete={signup ? "new-password" : "current-password"} />
      {signup && <Field label="Hemmaflygplats (valfritt, t.ex. ARN)" name="home_airport" maxLength={3} pattern="[A-Za-z]{3}" />}
      {error && <Alert>{error}</Alert>}
      <button disabled={busy} className={`${btnPrimary} w-full`}>{busy ? "Vänta…" : signup ? "Skapa konto" : "Logga in"}</button>
      <p className="text-sm text-muted">
        {signup ? "Har du redan ett konto? " : "Ny hos oss? "}
        <Link className="font-semibold text-pitch underline" href={`${signup ? "/login" : "/signup"}${suffix}`}>{signup ? "Logga in" : "Skapa konto"}</Link>
      </p>
    </form>
  );
}
