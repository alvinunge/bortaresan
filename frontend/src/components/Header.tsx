"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useAuth } from "@/lib/auth";
import Logo from "./Logo";

// Site header with navigation and auth links.
export default function Header() {
  const { user, logout } = useAuth();
  const router = useRouter();
  const link = "rounded px-2 py-1 font-medium text-scarf hover:underline underline-offset-4";
  return (
    <header className="on-dark bg-terrace">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-2 px-4 py-3 sm:px-6">
        <Logo />
        <nav aria-label="Huvudmeny" className="flex items-center gap-1">
          <Link href="/trips" className={link}>Resor</Link>
          {user ? (
            <>
              <Link href="/account" className={link}>Mina sidor</Link>
              <button className={link} onClick={() => logout().then(() => router.push("/"))}>Logga ut</button>
            </>
          ) : user === null ? (
            <Link href="/login" className={`${link} font-semibold`}>Logga in</Link>
          ) : null}
        </nav>
      </div>
    </header>
  );
}
