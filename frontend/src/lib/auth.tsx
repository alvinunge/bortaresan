"use client";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api, type User } from "./api";

type Auth = { user: User | null | undefined; setUser: (u: User | null) => void; logout: () => Promise<void> };
const Ctx = createContext<Auth | null>(null);

// Loads GET /me once and shares the user (undefined = loading, null = logged out).
export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  useEffect(() => {
    api.me().then(setUser, () => setUser(null));
  }, []);
  const logout = async () => {
    await api.logout().catch(() => {});
    setUser(null);
  };
  return <Ctx.Provider value={{ user, setUser, logout }}>{children}</Ctx.Provider>;
}

// Access the shared auth state.
export function useAuth() {
  const c = useContext(Ctx);
  if (!c) throw new Error("useAuth outside AuthProvider");
  return c;
}
