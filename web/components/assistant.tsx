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
import { useApp } from "@/lib/app";
import type { SourceView } from "./assistant-rules";
import type { SubjectFacts } from "./assistant/suggest";

export type AssistantMode = "side" | "full";
interface Ctx { open: boolean; show: () => void; hide: () => void; ask: (q: string) => void; setSubject: (s: string | undefined, facts?: SubjectFacts) => void }
const AssistantPanel = dynamic(() => import("./assistant-panel").then((m) => m.AssistantPanel), { ssr: false });
const AC = createContext<Ctx>({ open: false, show: () => undefined, hide: () => undefined, ask: () => undefined, setSubject: () => undefined });
export const useAssistant = () => useContext(AC);
interface Subject { path: string; text: string | undefined; facts?: SubjectFacts }

export function AssistantProvider({ children }: { children: ReactNode }) {
  const { project, feature, drawerOpen, me } = useApp();
  const path = usePathname();
  const [open, setOpen] = useState(false);
  // Always opens beside the page (never remembered as full screen), so the page and its sidebar stay in view.
  const [mode, setMode] = useState<AssistantMode>("side");
  const [subjectState, setSubjectState] = useState<Subject>({ path, text: undefined });
  const here = subjectState.path === path;
  const subject = here ? subjectState.text : undefined;
  const facts = here ? subjectState.facts : undefined;
  const setSubject = useCallback((text: string | undefined, f?: SubjectFacts) => setSubjectState({ path, text, facts: f }), [path]);
  const [view, setView] = useState<SourceView | null>(null);
  const projectId = project?.id;
  const owner = me?.id ?? "";
  const openPanel = useCallback(() => setOpen(true), []);
  const close = useCallback(() => { setOpen(false); setMode("side"); }, []);
  /** The conversation engine loads on the first question; the page does not pay for it before that. */
  const ask = useCallback((q: string) => {
    if (!projectId || !q.trim()) return;
    setOpen(true); setView(null);
    import("./assistant-engine").then((m) => m.ask(q, projectId, path, owner));
  }, [projectId, path, owner]);
  const value = useMemo(() => ({ open, show: openPanel, hide: close, ask, setSubject }), [open, openPanel, close, ask, setSubject]);
  const enabled = feature("ask_why") && !!project;
  return (
    <AC.Provider value={value}>
      {children}
      {enabled && open && <AssistantPanel path={path} projectId={projectId ?? ""} owner={owner} subject={subject} facts={facts} view={view} setView={setView}
        onAsk={ask} onClose={close} asDrawer={!drawerOpen} mode={mode} setMode={setMode} />}
    </AC.Provider>
  );
}
