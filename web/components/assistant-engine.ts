/** The assistant's conversation, kept outside React so the panel can come and go. Every finished turn is saved to the
 *  conversation history (per person and project), so past chats can be reopened, renamed or deleted. */
import { api, beacon, errorText } from "@/lib/api";
import type { AskAnswer } from "@/lib/models";
import { guideFor } from "./assistant-guides";
import { HELP, OVERRIDE, STEP_MS, STEPS, Turn } from "./assistant-rules";
import { getChat, newChatId, saveChat } from "./assistant/history";
import { reducedMotion } from "./assistant/motion";

interface State { projectId: string | null; owner: string; chatId: string | null; turns: Turn[]; sessionId: string | null }
const NO_TURNS: Turn[] = [];
let state: State = { projectId: null, owner: "", chatId: null, turns: NO_TURNS, sessionId: null };
let seq = 0;
const listeners = new Set<() => void>();
const timers = new Map<number, ReturnType<typeof setInterval>>();

function update(next: State) { state = next; listeners.forEach((fn) => fn()); }

function persist() {
  if (state.projectId && state.chatId) saveChat(state.owner, state.projectId, state.chatId, state.turns, state.sessionId);
}

export function subscribe(fn: () => void): () => void {
  listeners.add(fn);
  return () => { listeners.delete(fn); };
}

/** The turns of this project (a conversation never carries over to another project). */
export const turnsFor = (projectId: string): Turn[] => (state.projectId === projectId ? state.turns : NO_TURNS);
/** The id of the conversation on screen, or null for a new, empty one. */
export const currentChat = (projectId: string): string | null => (state.projectId === projectId ? state.chatId : null);

/** Starts a new, empty conversation (the old one stays in the history). */
export function reset(): void { update({ ...state, chatId: null, turns: NO_TURNS, sessionId: null }); }

/** Reopens a saved conversation. */
export function openChat(owner: string, projectId: string, id: string): void {
  const c = getChat(owner, projectId, id);
  if (!c) return;
  seq = Math.max(seq, ...c.turns.map((x) => x.n));
  update({ projectId, owner, chatId: c.id, turns: c.turns.map((x) => ({ ...x, fresh: false })), sessionId: c.sessionId });
}

/** Called when the conversation on screen was deleted from the history. */
export function forget(id: string): void { if (state.chatId === id) reset(); }

const addTurn = (turn: Turn) => update({ ...state, turns: [...state.turns, turn] });
const patch = (n: number, p: Partial<Turn>) => update({ ...state, turns: state.turns.map((x) => (x.n === n ? { ...x, ...p } : x)) });

/** Records a thumbs up or down on an answer (clicking the same one again clears it). */
export function rate(n: number, v: "up" | "down"): void {
  const cur = state.turns.find((x) => x.n === n);
  if (!cur) return;
  const next = cur.feedback === v ? undefined : v;
  patch(n, { feedback: next });
  if (next) beacon("ask_feedback", { value: next });
  persist();
}

/** Marks an answer as read, so it is not revealed again when the panel re-renders. */
export function settle(n: number): void { if (state.turns.some((x) => x.n === n && x.fresh)) patch(n, { fresh: false }); }

function startProgress(n: number) {
  timers.set(n, setInterval(() => update({ ...state, turns: state.turns.map((x) =>
    (x.n === n && !x.a && !x.err ? { ...x, step: Math.min(x.step + 1, STEPS.length - 1) } : x)) }), STEP_MS));
}

/** Shows the finished answer (or error) and stops the step ticker. */
function finish(n: number, result: Partial<Turn>) {
  clearInterval(timers.get(n)); timers.delete(n);
  patch(n, { ...result, step: STEPS.length });
  persist();
}

/** Asks the service. The answer is held back until every "thinking" step has been on screen for STEP_MS (skipped when
 *  the person asked for less motion), so it never pops in before the steps have been read. */
async function sendAsk(n: number, q: string, projectId: string) {
  const t0 = performance.now();
  beacon("ask_why");
  let result: Partial<Turn>;
  try {
    const a = await api<AskAnswer & { session_id?: string }>("/ask", { method: "POST", body: { project_id: projectId, question: q, session_id: state.sessionId } });
    update({ ...state, sessionId: a.session_id || state.sessionId });
    result = { a, ms: performance.now() - t0, fresh: true };
  } catch (e) { result = { err: errorText(e) }; }
  const wait = reducedMotion() ? 0 : Math.max(0, STEPS.length * STEP_MS - (performance.now() - t0));
  if (wait) setTimeout(() => finish(n, result), wait); else finish(n, result);
}

/** Answers a page-help question or declines a rule override locally; anything else goes to the Ask service. */
export function ask(raw: string, projectId: string, path: string, owner = ""): void {
  const q = raw.trim();
  if (!q) return;
  if (state.projectId !== projectId || state.owner !== owner) update({ projectId, owner, chatId: null, turns: NO_TURNS, sessionId: null });
  if (!state.chatId) update({ ...state, chatId: newChatId() });
  const n = ++seq;
  const at = Date.now();
  const { g } = guideFor(path);
  const faq = g.faq.find((f) => f.q.toLowerCase() === q.toLowerCase().replace(/[?.!]*$/, "?"));
  if (faq || HELP.test(q)) { addTurn({ n, q, at, kind: "guide", guide: faq || null, step: STEPS.length }); persist(); return; }
  if (OVERRIDE.test(q)) { beacon("ask_blocked"); addTurn({ n, q, at, kind: "blocked", step: STEPS.length }); persist(); return; }
  addTurn({ n, q, at, kind: "ask", step: 0 });
  startProgress(n);
  void sendAsk(n, q, projectId);
}
