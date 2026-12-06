"use client";
/** The project assistant: available on every page (the AI button, bottom right), aware of which page you are on.
 *  - Questions about the project go to the backend Ask service (POST /ask): answers come only from this project's
 *    documents and saved results, every fact is checked against its source, and it abstains instead of guessing.
 *  - Questions about how to use the current page are answered from a built-in guide (no AI involved).
 *  - Attempts to override its rules, or to make it change data, are declined before anything is sent.
 *  It opens as a side panel or, expanded, as a full workspace with the conversation history and the sources. */
import dynamic from "next/dynamic";
import { usePathname } from "next/navigation";
import { createContext, ReactNode, useCallback, useContext, useMemo, useState } from "react";
import { store } from "@/lib/api";
import { useApp } from "@/lib/app";
import type { SourceView } from "./assistant-rules";

export type AssistantMode = "side" | "full";
interface Ctx { open: boolean; show: () => void; hide: () => void; ask: (q: string) => void; setSubject: (s: string | undefined) => void }
const AssistantPanel = dynamic(() => import("./assistant-panel").then((m) => m.AssistantPanel), { ssr: false });
const AC = createContext<Ctx>({ open: false, show: () => undefined, hide: () => undefined, ask: () => undefined, setSubject: () => undefined });
export const useAssistant = () => useContext(AC);
const MODE_KEY = "pd_as_mode";

function useMode(): [AssistantMode, (m: AssistantMode) => void] {
  const [mode, setModeState] = useState<AssistantMode>(() => (typeof window !== "undefined" && store.get(MODE_KEY) === "full" ? "full" : "side"));
  const setMode = useCallback((m: AssistantMode) => { store.set(MODE_KEY, m); setModeState(m); }, []);
  return [mode, setMode];
}

export function AssistantProvider({ children }: { children: ReactNode }) {
  const { project, feature, drawerOpen, me } = useApp();
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const [mode, setMode] = useMode();
  const [subjectState, setSubjectState] = useState<{ path: string; text: string | undefined }>({ path, text: undefined });
  const subject = subjectState.path === path ? subjectState.text : undefined;
  const setSubject = useCallback((text: string | undefined) => setSubjectState({ path, text }), [path]);
  const [view, setView] = useState<SourceView | null>(null);
  const projectId = project?.id;
  const owner = me?.id ?? "";
  const openPanel = useCallback(() => setOpen(true), []);
  /** The conversation engine loads on the first question; the page does not pay for it before that. */
  const ask = useCallback((q: string) => {
    if (!projectId || !q.trim()) return;
    setOpen(true); setView(null);
    import("./assistant-engine").then((m) => m.ask(q, projectId, path, owner));
  }, [projectId, path, owner]);
  const value = useMemo(() => ({ open, show: openPanel, hide: () => setOpen(false), ask, setSubject }), [open, openPanel, ask, setSubject]);
  const enabled = feature("ask_why") && !!project;
  return (
    <AC.Provider value={value}>
      {children}
      {enabled && open && <AssistantPanel path={path} projectId={projectId ?? ""} owner={owner} subject={subject} view={view} setView={setView}
        onAsk={ask} onClose={() => setOpen(false)} asDrawer={!drawerOpen} mode={mode} setMode={setMode} />}
    </AC.Provider>
  );
}
