"use client";
/** The assistant panel. Side mode: a resizable panel on the right (history opens inside it). Full mode: a workspace
 *  over the page with the conversation history on the left, the chat in the middle and the sources on the right. */
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { api } from "@/lib/api";
import { useApp } from "@/lib/app";
import { assistantName, docName } from "@/lib/humanize";
import type { AskSource, DocRow } from "@/lib/models";
import type { AssistantMode } from "./assistant";
import { AnswerCard, BlockedAnswer, GuideAnswer, Progress } from "./assistant-answers";
import { guideFor, PageGuide } from "./assistant-guides";
import { currentChat, forget, openChat, reset, subscribe, turnsFor } from "./assistant-engine";
import type { SourceView, Turn } from "./assistant-rules";
import { HistoryList } from "./assistant/history-list";
import { usePageTab } from "./assistant/page-tab";
import { useSideWidth } from "./assistant/resize";
import type { SubjectFacts } from "./assistant/suggest";
import { AssistantWelcome } from "./assistant/welcome";
import { Icon } from "./icons";
import { PdfHighlight } from "./ui";

interface PanelProps {
  path: string; projectId: string; owner: string; subject?: string; facts?: SubjectFacts; view: SourceView | null; setView: (v: SourceView | null) => void;
  onAsk: (q: string) => void; onClose: () => void; asDrawer: boolean; mode: AssistantMode; setMode: (m: AssistantMode) => void;
}

/** How many documents the project has (shown while an answer is being prepared). */
function useDocCount(projectId: string): number | null {
  const [docs, setDocs] = useState<{ projectId: string; n: number } | null>(null);
  const known = docs?.projectId === projectId;
  useEffect(() => {
    if (!projectId || known) return;
    api<DocRow[]>(`/projects/${projectId}/documents`).then((d) => setDocs({ projectId, n: d.length })).catch(() => setDocs({ projectId, n: 0 }));
  }, [projectId, known]);
  return docs && known ? docs.n : null;
}

interface HeadProps { guide: PageGuide; subject?: string; mode: AssistantMode; histOpen: boolean; onHistory: () => void; onNew: () => void; onMode: () => void; onClose: () => void }

function PanelHead({ guide, subject, mode, histOpen, onHistory, onNew, onMode, onClose }: HeadProps) {
  const { t } = useApp();
  const full = mode === "full";
  return (
    <div className="as-head2">
      <span className="as-orb" aria-hidden="true"><Icon name="sparkles" size={16} /></span>
      <div className="grow u-min0"><b>{t("Procurement AI")}</b>
        <div className="as-ctx"><Icon name={guide.icon} size={12} />{t("Looking at")}: {t(guide.title)}{subject ? ` · ${subject}` : ""}</div></div>
      {!full && <button type="button" className={`icon ${histOpen ? "on" : ""}`} onClick={onHistory} aria-pressed={histOpen} aria-label={t("Conversation history")} title={t("History")}>
        <Icon name="history" size={17} /></button>}
      <button type="button" className="icon" onClick={onNew} aria-label={t("New chat")} title={t("New chat")}><Icon name="edit" size={16} /></button>
      <button type="button" className="icon" onClick={onMode} id="as-expand" aria-label={t(full ? "Collapse to side panel" : "Expand to full screen")}
        title={t(full ? "Collapse" : "Expand")}><Icon name={full ? "shrink" : "expand"} size={16} /></button>
      <button type="button" className="icon" onClick={onClose} aria-label={t("Close assistant")} title={t("Close")}><Icon name="close" size={17} /></button>
    </div>
  );
}

function SourceDetail({ view, onBack }: { view: SourceView; onBack: () => void }) {
  const { t, project } = useApp();
  const { src, num } = view;
  return (
    <div className="as-srcview">
      <button type="button" className="subtle sm" onClick={onBack}><Icon name="chevronLeft" size={14} />{t("Back")}</button>
      <div className="as-source-title"><span className="num">{num}</span>
        <b>{src.type === "document" ? docName(src.filename) : `${t("Saved result")}: ${assistantName(src.agent)}`}</b>
        {src.type === "document" && <span className="muted small">{t("Page")} {src.page}</span>}</div>
      {src.type === "document" && src.filename ? <PdfHighlight projectId={project?.id ?? ""} src={src} />
        : <><blockquote className="quote"><span>“{src.quote}”</span></blockquote>
          <p className="small muted">{t("This is a saved result from the")} {assistantName(src.agent)} {t(
            "assistant. It is stored with its sources and can be audited under AI governance.")}</p></>}
    </div>
  );
}

interface TurnProps { tn: Turn; guide: PageGuide; docs: number | null; onAsk: (q: string) => void; onSource: (s: AskSource, n: number) => void }

function TurnView({ tn, guide, docs, onAsk, onSource }: TurnProps) {
  const { t } = useApp();
  let body;
  if (tn.kind === "guide") body = <GuideAnswer guide={guide} faq={tn.guide || null} />;
  else if (tn.kind === "blocked") body = <BlockedAnswer />;
  else if (tn.err) body = <div className="ans-card flat"><p className="as-err">{t("Something went wrong")}: {tn.err}</p>
    <button type="button" className="link small" onClick={() => onAsk(tn.q)}>{t("Try again")}</button></div>;
  else if (!tn.a) body = <Progress step={tn.step} docs={docs} />;
  else body = <AnswerCard tn={tn} onSource={onSource} onAsk={onAsk} />;
  return (
    <div className="as-turn">
      <div className="as-q"><div className="bubble">{tn.q}</div></div>
      <div className="as-a"><span className="as-av" aria-hidden="true"><Icon name="sparkles" size={13} /></span>
        <div className="grow u-min0">{body}</div></div>
    </div>
  );
}

function Compose({ onAsk, full }: { onAsk: (q: string) => void; full: boolean }) {
  const { t } = useApp();
  const [text, setText] = useState("");
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { ref.current?.focus(); }, [full]);
  const grow = (el: HTMLTextAreaElement) => { el.style.height = "auto"; el.style.height = `${Math.min(el.scrollHeight, 160)}px`; };
  const submit = () => { if (text.trim()) { onAsk(text); setText(""); if (ref.current) ref.current.style.height = "auto"; } };
  return (
    <form className="as-compose2" onSubmit={(e) => { e.preventDefault(); submit(); }}>
      <div className="cmp-box">
        <textarea ref={ref} rows={1} value={text} onChange={(e) => { setText(e.target.value); grow(e.target); }} placeholder={t("Ask about bids, suppliers, delivery or documents…")}
          aria-label={t("Message the assistant")} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); } }} />
        <button disabled={!text.trim()} aria-label={t("Send")} className="cmp-send"><Icon name="send" size={15} /></button>
      </div>
    </form>
  );
}

/** Escape: closes the source view, then leaves full screen, then closes the panel. */
function useEscape(view: SourceView | null, setView: (v: SourceView | null) => void, mode: AssistantMode, setMode: (m: AssistantMode) => void, close: () => void, active: boolean) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented || !active || document.querySelector(".dialog")) return;
      if (view) setView(null); else if (mode === "full") setMode("side"); else close();
    };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [view, setView, mode, setMode, close, active]);
}

function useScrollEnd(turns: Turn[]) {
  const end = useRef<HTMLDivElement>(null);
  const count = turns.length;
  const last = turns[count - 1];
  const settled = !!last?.a || !!last?.err;
  const revealed = settled && !last?.fresh;                  // a fresh answer is revealed block by block, then settles
  useEffect(() => { if (count) end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [count, settled, revealed]);
  return end;
}

export function AssistantPanel(p: PanelProps) {
  const { t } = useApp();
  const { subject, view, setView, onAsk, mode, setMode, owner, projectId } = p;
  const turns = useSyncExternalStore(subscribe, () => turnsFor(projectId), () => turnsFor(projectId));
  const chatId = useSyncExternalStore(subscribe, () => currentChat(projectId), () => null);
  const docs = useDocCount(projectId);
  const { g: guide } = guideFor(p.path);
  const [histOpen, setHistOpen] = useState(false);
  const full = mode === "full";
  const end = useScrollEnd(turns);
  const { width, handle } = useSideWidth(!full);
  useEscape(view, setView, mode, setMode, p.onClose, p.asDrawer || full);
  const tab = usePageTab();
  const suggestions = guide.suggestions({ subject, title: p.facts?.title, vendors: p.facts?.vendors ?? [], tab });
  const onSource = useCallback((src: AskSource, num: number) => setView({ src, num }), [setView]);
  const newChat = () => { reset(); setView(null); setHistOpen(false); };
  const open = (id: string) => { openChat(owner, projectId, id); setView(null); setHistOpen(false); };
  const ask = (q: string) => { setHistOpen(false); onAsk(q); };
  const history = <HistoryList owner={owner} projectId={projectId} activeId={chatId} onOpen={open} onNew={newChat} onDeleted={(id) => forget(id)} />;
  const chat = (
    <div className="as-body2" aria-live="polite">
      {turns.length === 0 && <AssistantWelcome guide={guide} suggestions={suggestions} onAsk={ask} />}
      {turns.map((tn) => <TurnView key={tn.n} tn={tn} guide={guide} docs={docs} onAsk={ask} onSource={onSource} />)}
      <div ref={end} />
    </div>);
  return (
    <aside className={`assistant as2 ${full ? "full" : "as-side"}`} id={p.asDrawer ? "drawer" : "assistant"} aria-label={t("Assistant")}
      role={full ? "dialog" : "complementary"} aria-modal={full || undefined} style={full ? undefined : { width }}>
      {!full && handle}
      <PanelHead guide={guide} subject={subject} mode={mode} histOpen={histOpen} onHistory={() => setHistOpen(!histOpen)} onNew={newChat}
        onMode={() => setMode(full ? "side" : "full")} onClose={p.onClose} />
      {full ? (
        <div className={`as-work ${view ? "has-src" : ""}`}>
          <div className="as-col hist-col">{history}</div>
          <div className="as-col chat-col">{chat}<Compose onAsk={ask} full /></div>
          {view && <div className="as-col src-col"><SourceDetail view={view} onBack={() => setView(null)} /></div>}
        </div>) : (<>
          {histOpen ? <div className="as-body2">{history}</div> : view ? <div className="as-body2"><SourceDetail view={view} onBack={() => setView(null)} /></div> : chat}
          <Compose onAsk={ask} full={false} />
        </>)}
    </aside>
  );
}
