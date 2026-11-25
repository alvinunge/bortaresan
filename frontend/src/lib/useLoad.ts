"use client";
import { useEffect, useState } from "react";
import { errorMessage } from "./api";

// Loads data when `key` changes (null = don't load); exposes reload and a local setter.
export function useLoad<T>(key: string | null, fn: () => Promise<T>) {
  const [s, setS] = useState<{ key?: string; data?: T; error?: string }>({});
  const [n, setN] = useState(0);
  useEffect(() => {
    if (key === null) return;
    let live = true;
    fn().then(
      (data) => live && setS({ key, data }),
      (e) => live && setS({ key, error: errorMessage(e) }),
    );
    return () => {
      live = false;
    };
    // fn is recreated each render; key + n identify the request.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, n]);
  const ready = key !== null && s.key === key;
  return {
    data: ready ? s.data : undefined,
    error: ready ? s.error : undefined,
    loading: !ready,
    reload: () => setN((v) => v + 1),
    setData: (data: T) => key !== null && setS({ key, data }),
  };
}
