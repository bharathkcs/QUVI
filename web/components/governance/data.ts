/** AI governance: shared types, the page's data loader, run statistics and the plain-language facts about each assistant. */
import { api } from "@/lib/api";
import { agentCode } from "@/lib/humanize";
import type { AiModels, DocRow, PendingDecision, RunRow, RunsPage, SettingsResponse } from "@/lib/models";
import type { IconName } from "../icons";

export interface GovData { runs: RunsPage; ai: AiModels; docs: DocRow[]; dec: PendingDecision[] }
export type TabKey = "overview" | "decisions" | "activity" | "controls";

/** Older links (?tab=audit, ?tab=models …) still land on the right tab. */
export const OLD_TAB: Record<string, TabKey> = { audit: "activity", assistants: "controls", safety: "controls", models: "controls" };

export async function loadGov(pid: string): Promise<GovData> {
  const [runs, st, docs, dec] = await Promise.all([api<RunsPage>(`/runs?project_id=${pid}&limit=200`), api<SettingsResponse>(`/settings?project_id=${pid}`),
    api<DocRow[]>(`/projects/${pid}/documents`).catch((): DocRow[] => []), api<PendingDecision[]>(`/decisions/pending?project_id=${pid}`).catch((): PendingDecision[] => [])]);
  return { runs, ai: st.ai_models, docs, dec };
}

/** Outcome of every saved result, in plain words: finished alone, left a decision to a person, lacked data, failed. */
export interface Outcomes { total: number; ok: number; human: number; missing: number; failed: number }
export function outcomes(runs: RunRow[]): Outcomes {
  const n = (s: string[]) => runs.filter((r) => s.includes(r.status)).length;
  return { total: runs.length, ok: n(["ok"]), human: n(["needs_human"]), missing: n(["insufficient_data"]), failed: n(["failed", "error"]) };
}

export interface AgentStat { runs: number; ok: number; human: number; missing: number; failed: number; last?: string; latency: number[] }
export function statsByAgent(runs: RunRow[]): Record<string, AgentStat> {
  const s: Record<string, AgentStat> = {};
  for (const r of runs) {
    const c = agentCode(r.agent);
    const x = (s[c] ||= { runs: 0, ok: 0, human: 0, missing: 0, failed: 0, latency: [] });
    x.runs += 1;
    if (r.status === "ok") x.ok += 1; else if (r.status === "needs_human") x.human += 1;
    else if (r.status === "insufficient_data") x.missing += 1; else if (r.status === "failed" || r.status === "error") x.failed += 1;
    if (r.latency_ms != null) x.latency.push(r.latency_ms);
    if (!x.last || r.started_at > x.last) x.last = r.started_at;
  }
  return s;
}

export const hiddenTextCount = (docs: DocRow[]): number => docs.reduce((n, x) => n + (x.suspicious_content?.length || 0), 0);

/** How each assistant decides and what it reads, for the assistant cards and the Models & data tab. */
export interface AgentFacts { icon: IconName; hue: string; decides: string; reads: string; model?: string }
export const AGENT_FACTS: Record<string, AgentFacts> = {
  A1: { icon: "mail", hue: "sky", decides: "Fixed filing rules match each email to a package", reads: "Bid emails and their attachments" },
  A2: { icon: "shield", hue: "green", decides: "Fixed rules give the label; a ranking model only orders suppliers", reads: "Tax and company registries, debarment lists, past deliveries", model: "vendor_risk_rank" },
  A3: { icon: "scale", hue: "iris", decides: "Fixed rules level every bid; a model flags unusual prices", reads: "Bids, the bill of quantities, your specification", model: "price_anomaly" },
  A4: { icon: "file", hue: "violet", decides: "Each clause is compared with fixed rules; a model sorts clause types", reads: "Your specification and the supplier's documents", model: "clause_classifier" },
  A5: { icon: "factory", hue: "amber", decides: "A prediction model trained on past orders, checked against benchmarks", reads: "Supplier quotes, past orders, market benchmarks", model: "lead_time" },
  A6: { icon: "globe", hue: "teal", decides: "A model scores each event; fixed rules decide who is alerted", reads: "News and shipping feeds for your routes", model: "event_severity" },
  A7: { icon: "gauge", hue: "rose", decides: "10,000 simulated deliveries from the lead time and route events", reads: "Lead time ranges, route disruptions, your schedule" },
  A8: { icon: "layers", hue: "teal", decides: "Fixed rules check each product against every must-have clause", reads: "Datasheets and your specification", model: "item_matcher" },
  A9: { icon: "search", hue: "sky", decides: "Fixed rules rank companies only on what their source pages say", reads: "Public company registers (off until allowed)" },
};

export const pct = (a: number, b: number): number => (b ? Math.round((a / b) * 100) : 0);
export const median = (xs: number[]): number | null => {
  if (!xs.length) return null;
  const s = [...xs].sort((a, b) => a - b);
  return s[Math.floor(s.length / 2)];
};

const DAY_MS = 864e5;
export const WEEK_DAYS = 7;

/** One day of the week chart: how many results finished alone, went to a person, needed data or failed. */
export interface DayCount { day: string; ok: number; human: number; missing: number; failed: number; total: number }

/** The last 7 days of activity: ending today, or on the latest record when nothing ran this week (`current` false). */
export function lastWeek(runs: RunRow[], now = Date.now()): { runs: RunRow[]; days: DayCount[]; end: string; current: boolean } {
  const latest = runs.reduce((m, r) => (r.started_at > m ? r.started_at : m), "");
  const current = !latest || now - new Date(latest).getTime() < WEEK_DAYS * DAY_MS;
  const endMs = current ? now : new Date(latest).getTime();
  const days: DayCount[] = Array.from({ length: WEEK_DAYS }, (_, i) => ({
    day: new Date(endMs - (WEEK_DAYS - 1 - i) * DAY_MS).toISOString().slice(0, 10), ok: 0, human: 0, missing: 0, failed: 0, total: 0 }));
  const byDay = new Map(days.map((d) => [d.day, d]));
  const inWeek = runs.filter((r) => byDay.has(r.started_at.slice(0, 10)));
  for (const r of inWeek) {
    const d = byDay.get(r.started_at.slice(0, 10));
    if (!d) continue;
    d.total += 1;
    if (r.status === "ok") d.ok += 1; else if (r.status === "needs_human") d.human += 1;
    else if (r.status === "insufficient_data") d.missing += 1; else if (r.status === "failed" || r.status === "error") d.failed += 1;
  }
  return { runs: inWeek, days, end: new Date(endMs).toISOString().slice(0, 10), current };
}

/** Project roles that see the Controls tab (approvers and owners); everyone else sees a short list under Overview. */
export type ProjectRole = "owner" | "approver" | "viewer";
export const LEAD_ROLES: ProjectRole[] = ["owner", "approver"];
