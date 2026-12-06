/** Which tab of the current page is on screen (package and item pages), so the assistant can suggest questions about it.
 *  Tab bars announce their tab here; the announcement only counts on the page (path and query) it was made on. */
import { useSyncExternalStore } from "react";
import { useHash } from "@/lib/hooks";

interface TabNote { at: string; tab: string }

const NONE: TabNote = { at: "", tab: "" };
let note: TabNote = NONE;
const listeners = new Set<() => void>();

const here = (): string => (typeof window === "undefined" ? "" : `${location.pathname}${location.search}`);

/** Called by a tab bar whenever its visible tab changes. */
export function announceTab(tab: string): void {
  const next = { at: here(), tab };
  if (next.at === note.at && next.tab === note.tab) return;
  note = next;
  listeners.forEach((fn) => fn());
}

function subscribe(fn: () => void): () => void {
  listeners.add(fn);
  return () => { listeners.delete(fn); };
}

/** The tab on screen: the announced one for this page, else the one named in the URL hash. */
export function usePageTab(): string {
  const n = useSyncExternalStore(subscribe, () => note, () => NONE);
  const hash = useHash();
  return n.at && n.at === here() ? n.tab : hash;
}
