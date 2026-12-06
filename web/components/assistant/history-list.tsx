"use client";
/** The list of past conversations for this project, grouped by day: open, rename or delete one, or start a new chat. */
import { FormEvent, useState, useSyncExternalStore } from "react";
import { useApp } from "@/lib/app";
import { Icon } from "../icons";
import { ageGroup, Chat, deleteChat, historyVersion, listChats, renameChat, subscribeHistory } from "./history";

export function useChats(owner: string, projectId: string): Chat[] {
  const v = useSyncExternalStore(subscribeHistory, historyVersion, () => 0);
  const [cache, setCache] = useState<{ v: number; key: string; list: Chat[] }>({ v: -1, key: "", list: [] });
  const key = `${owner}|${projectId}|${v}`;
  if (cache.key !== key) {
    const list = typeof window === "undefined" ? [] : listChats(owner, projectId);
    setCache({ v, key, list });
    return list;
  }
  return cache.list;
}

const shortTime = (ts: number, locale: string): string => {
  const d = new Date(ts);
  return ageGroup(ts) === "Today" ? d.toLocaleTimeString(locale, { hour: "numeric", minute: "2-digit" })
    : d.toLocaleDateString(locale, { day: "numeric", month: "short" });
};

interface RowProps { c: Chat; active: boolean; owner: string; projectId: string; onOpen: (id: string) => void; onDeleted: (id: string) => void }

function ChatRow({ c, active, owner, projectId, onOpen, onDeleted }: RowProps) {
  const { t, confirm, locale } = useApp();
  const [editing, setEditing] = useState(false);
  const save = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    renameChat(owner, projectId, c.id, String(new FormData(e.currentTarget).get("title") || ""));
    setEditing(false);
  };
  const remove = async () => {
    if (!(await confirm({ title: t("Delete this conversation?"), body: c.title, confirmLabel: t("Delete"), danger: true }))) return;
    deleteChat(owner, projectId, c.id); onDeleted(c.id);
  };
  if (editing) return (
    <form className="hist-row editing" onSubmit={save}>
      <input name="title" defaultValue={c.title} aria-label={t("Conversation name")} autoFocus maxLength={60}
        onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); setEditing(false); } }} />
      <button type="submit" className="icon" aria-label={t("Save name")}><Icon name="check" size={15} /></button>
    </form>);
  return (
    <div className={`hist-row ${active ? "on" : ""}`}>
      <button type="button" className="hist-open" onClick={() => onOpen(c.id)} aria-current={active ? "true" : undefined}>
        <Icon name="message" size={14} /><span className="hist-t">{c.title}</span>
        <span className="hist-m">{shortTime(c.updated, locale)} · {c.turns.length}</span></button>
      <button type="button" className="icon hist-act" onClick={() => setEditing(true)} aria-label={`${t("Rename")}: ${c.title}`} title={t("Rename")}><Icon name="edit" size={13} /></button>
      <button type="button" className="icon hist-act" onClick={remove} aria-label={`${t("Delete")}: ${c.title}`} title={t("Delete")}><Icon name="trash" size={13} /></button>
    </div>);
}

interface ListProps { owner: string; projectId: string; activeId: string | null; onOpen: (id: string) => void; onNew: () => void; onDeleted: (id: string) => void; limit?: number }

export function HistoryList({ owner, projectId, activeId, onOpen, onNew, onDeleted, limit }: ListProps) {
  const { t } = useApp();
  const [q, setQ] = useState("");
  const all = useChats(owner, projectId);
  const needle = q.trim().toLowerCase();
  const chats = (needle ? all.filter((c) => c.title.toLowerCase().includes(needle) || c.turns.some((x) => x.q.toLowerCase().includes(needle))) : all).slice(0, limit);
  const groups = chats.reduce<[string, Chat[]][]>((acc, c) => {
    const g = ageGroup(c.updated);
    const last = acc[acc.length - 1];
    if (last && last[0] === g) last[1].push(c); else acc.push([g, [c]]);
    return acc;
  }, []);
  return (
    <nav className="hist" aria-label={t("Conversation history")}>
      <button type="button" className="hist-new" onClick={onNew}><Icon name="plus" size={15} />{t("New chat")}</button>
      {all.length > 4 && <label className="hist-search"><Icon name="search" size={13} /><input value={q} onChange={(e) => setQ(e.target.value)}
        placeholder={t("Search past questions")} aria-label={t("Search past questions")} /></label>}
      {groups.map(([g, cs]) => (
        <div key={g} className="hist-g"><div className="hist-gl">{t(g)}</div>
          {cs.map((c) => <ChatRow key={c.id} c={c} active={c.id === activeId} owner={owner} projectId={projectId} onOpen={onOpen} onDeleted={onDeleted} />)}</div>))}
      {!all.length && <p className="hist-empty">{t("Your questions will be saved here so you can come back to them.")}</p>}
      {all.length > 0 && !chats.length && <p className="hist-empty">{t("No conversation matches.")}</p>}
    </nav>);
}
