"use client";
import { useCallback, useSyncExternalStore } from "react";
import { store } from "./api";

const listeners = new Set<() => void>();
function subscribe(fn: () => void): () => void {
  listeners.add(fn);
  window.addEventListener("storage", fn);
  return () => { listeners.delete(fn); window.removeEventListener("storage", fn); };
}

/** A browser-storage value as React state: null on the server and before hydration, then the stored text. Writes notify every
 *  component reading the same key, so no effect is needed to copy storage into state. */
export function useStoredString(key: string): [string | null, (v: string) => void] {
  const value = useSyncExternalStore(subscribe, () => store.get(key), () => null);
  const set = useCallback((v: string) => { store.set(key, v); listeners.forEach((fn) => fn()); }, [key]);
  return [value, set];
}

/** True while the page is loaded in the browser: false for the server render and the hydration pass. */
export function useIsClient(): boolean {
  return useSyncExternalStore(() => () => {}, () => true, () => false);
}

function subscribeHash(fn: () => void): () => void {
  window.addEventListener("hashchange", fn);
  return () => window.removeEventListener("hashchange", fn);
}

/** The URL fragment without the leading "#": empty on the server and during hydration. */
export function useHash(): string {
  return useSyncExternalStore(subscribeHash, () => location.hash.slice(1), () => "");
}
