/** AI governance: shared types, the page's data loader, run statistics and the plain-language facts about each assistant. */
import { api } from "@/lib/api";
import { agentCode } from "@/lib/humanize";
import type { AiModels, DocRow, PendingDecision, RunRow, RunsPage, SettingsResponse } from "@/lib/models";
import type { IconName } from "../icons";

export interface GovData { runs: RunsPage; ai: AiModels; docs: DocRow[]; dec: PendingDecision[] }
export type TabKey = "overview" | "assistants" | "audit" | "safety" | "models";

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
};

export const pct = (a: number, b: number): number => (b ? Math.round((a / b) * 100) : 0);
export const median = (xs: number[]): number | null => {
  if (!xs.length) return null;
  const s = [...xs].sort((a, b) => a - b);
  return s[Math.floor(s.length / 2)];
};
