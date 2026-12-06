/** Saved assistant conversations, per person and per project, kept in this browser (localStorage). Only finished turns
 *  are stored, without the bulky technical details, so a conversation reopens exactly as it was read. */
import { store } from "@/lib/api";
import type { AskAnswer } from "@/lib/models";
import type { Turn } from "../assistant-rules";

export interface Chat { id: string; title: string; created: number; updated: number; sessionId: string | null; turns: Turn[] }

const MAX_CHATS = 30;
const MAX_TURNS = 40;
const TITLE_MAX = 60;
const listeners = new Set<() => void>();
let version = 0;

const keyOf = (owner: string, projectId: string): string => `pd_chats_${owner || "me"}_${projectId}`;
const notify = (): void => { version += 1; listeners.forEach((fn) => fn()); };

export const subscribeHistory = (fn: () => void): (() => void) => { listeners.add(fn); return () => { listeners.delete(fn); }; };
export const historyVersion = (): number => version;

export const newChatId = (): string => `c${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;

export function titleFrom(q: string): string {
  const one = q.replace(/\s+/g, " ").trim();
  return one.length > TITLE_MAX ? `${one.slice(0, TITLE_MAX - 1)}…` : one;
}

function read(owner: string, projectId: string): Chat[] {
  try {
    const raw: unknown = JSON.parse(store.get(keyOf(owner, projectId)) || "[]");
    return Array.isArray(raw) ? (raw as Chat[]).filter((c) => c && typeof c.id === "string" && Array.isArray(c.turns)) : [];
  } catch { return []; }
}

function write(owner: string, projectId: string, chats: Chat[]): void {
  let list = chats.slice(0, MAX_CHATS);
  for (let tries = 0; tries < 3; tries++) {
    try { localStorage.setItem(keyOf(owner, projectId), JSON.stringify(list)); break; }
    catch { list = list.slice(0, Math.max(1, Math.floor(list.length / 2))); }      // storage full: keep the newest half
  }
  notify();
}

/** The answer without what the screen never shows again (retrieval scores, prompt ids). */
function slim(a: AskAnswer): AskAnswer {
  const { answer, abstain, abstain_reason, status, refused_action, sources, claims, confidence, follow_ups, answer_markdown, followups, citations } = a;
  return { answer, abstain, abstain_reason, status, refused_action, sources, claims, confidence, follow_ups, answer_markdown, followups, citations };
}

const finished = (tn: Turn): boolean => tn.kind !== "ask" || !!tn.a || !!tn.err;
const storable = (tn: Turn): Turn => ({ ...tn, a: tn.a ? slim(tn.a) : undefined, fresh: false });

export function listChats(owner: string, projectId: string): Chat[] {
  return read(owner, projectId).sort((a, b) => b.updated - a.updated);
}

export function getChat(owner: string, projectId: string, id: string): Chat | undefined {
  return read(owner, projectId).find((c) => c.id === id);
}

/** Saves the finished turns of a conversation (creating it on first save). */
export function saveChat(owner: string, projectId: string, id: string, turns: Turn[], sessionId: string | null): void {
  const done = turns.filter(finished).slice(-MAX_TURNS).map(storable);
  if (!done.length) return;
  const chats = read(owner, projectId);
  const prev = chats.find((c) => c.id === id);
  const now = Date.now();
  const chat: Chat = { id, title: prev?.title || titleFrom(done[0].q), created: prev?.created || now, updated: now, sessionId, turns: done };
  write(owner, projectId, [chat, ...chats.filter((c) => c.id !== id)]);
}

export function renameChat(owner: string, projectId: string, id: string, title: string): void {
  const t = titleFrom(title);
  if (!t) return;
  write(owner, projectId, read(owner, projectId).map((c) => (c.id === id ? { ...c, title: t } : c)));
}

export function deleteChat(owner: string, projectId: string, id: string): void {
  write(owner, projectId, read(owner, projectId).filter((c) => c.id !== id));
}

/** "Today", "Yesterday", "This week" or "Older": the group a conversation is listed under. */
export function ageGroup(ts: number, now = Date.now()): string {
  const day = 86_400_000;
  const start = new Date(now); start.setHours(0, 0, 0, 0);
  if (ts >= start.getTime()) return "Today";
  if (ts >= start.getTime() - day) return "Yesterday";
  if (ts >= start.getTime() - 6 * day) return "This week";
  return "Older";
}
