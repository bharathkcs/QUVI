"use client";
/** Console page "AI settings & logs": the AI settings with where each value comes from, provider keys (present or
 *  missing only), this month's use by model, the AI call log and the AI-assisted decisions. */
import { useState } from "react";
import { useApp, useLoad } from "@/lib/app";
import { adminApi, Card, PageHead, useAdmin } from "./common";
import { Col, ExportLink, Filters, PagedTable, PageOf, Pick, SearchBox, ServerList, useClientPage, useServerPage, when } from "./paged";

interface Sourced { effective: string; override: string; environment: string; source: string }
interface AiRole extends Sourced { role: string; available: boolean }
interface AiOverview {
  mode: { effective: string; source: string; locked: boolean; options: string[] };
  roles: AiRole[];
  fallback: Sourced;
  budget: { cap_usd: number; spent_usd_month: number; state: string; source: string };
  keys: { name: string; state: "present" | "missing"; where: string }[];
  usage_this_month: { model: string; calls: number; tokens_in: number; tokens_out: number; cost_usd: number }[];
}
interface AiCall { id: string; at: string; user: string; project: string | null; agent: string; purpose: string; role: string; model: string;
  tokens_in: number; tokens_out: number; cost_usd: number; latency_ms: number | null; status: string; error: string | null }
interface AiCallsPage extends PageOf<AiCall> { models: string[]; statuses: string[] }
interface AiDecision { id: string; at: string; project: string | null; type: string; subject: string; recommended: string | null; status: string;
  chosen: string | null; decided_by: string | null; reason: string | null; basis: string | null; model_version: string | null }

const ROLE_NAMES: Record<string, string> = { REASONING: "Reasoning", EXTRACTION: "Reading documents", FAST: "Quick tasks", VISION: "Pictures and drawings", JUDGE: "Checking answers" };
const MODE_NAMES: Record<string, string> = { off: "Off (rules only)", cloud: "Cloud", local: "Local", hybrid: "Hybrid" };
const STATUS_TONE: Record<string, string> = { ok: "ok", cached: "grey", failed: "bad", blocked: "warn" };
const usd = (n: number | null | undefined, dp = 2): string => `USD ${(n ?? 0).toFixed(dp)}`;

function SourceChip({ source }: { source: string }) {
  const tone = source === "console" ? "info" : source.includes("locked") ? "warn" : "grey";
  return <span className={`chip ${tone}`} title="Where the current value comes from">{source}</span>;
}

type Draft = Record<string, string>;

const draftOf = (o: AiOverview): Draft => ({
  "ai.mode": o.mode.effective, "ai.fallback_model": o.fallback.override, "ai.monthly_budget_usd": String(o.budget.cap_usd || 0),
  ...Object.fromEntries(o.roles.map((r) => [`ai.model.${r.role}`, r.override])),
});

/** Saves every changed AI setting after one confirmation; each value is checked by the server first. */
function useSaveAi(reload: () => void) {
  const { confirm, toast } = useApp();
  return async (changes: [string, unknown][]) => {
    if (!changes.length) { toast("Nothing has changed."); return; }
    try {
      for (const [key, value] of changes) await adminApi(`/config/${encodeURIComponent(key)}/preview`, { method: "POST", body: { value } });
      const body = changes.map(([k, v]) => `${k} = ${v === "" ? "(use the environment value)" : String(v)}`).join("\n");
      if (!(await confirm({ title: "Apply these AI settings?", body, confirmLabel: "Apply" }))) return;
      for (const [key, value] of changes) await adminApi(`/config/${encodeURIComponent(key)}`, { method: "PUT", body: { value } });
      toast("AI settings saved.", "ok"); reload();
    } catch (e) { toast(e instanceof Error ? e.message : String(e), "bad"); }
  };
}

function ModeAndBudget({ o, d, set, off }: { o: AiOverview; d: Draft; set: (k: string, v: string) => void; off: boolean }) {
  const b = o.budget;
  return (<div className="grid g3">
    <label>AI mode <SourceChip source={o.mode.source} />
      <select value={d["ai.mode"]} disabled={off || o.mode.locked} onChange={(e) => set("ai.mode", e.target.value)} aria-label="AI mode">
        {o.mode.options.map((m) => <option key={m} value={m}>{MODE_NAMES[m] || m}</option>)}</select></label>
    <label>Fallback model <SourceChip source={o.fallback.source} />
      <input value={d["ai.fallback_model"]} disabled={off} placeholder={o.fallback.environment || "none"} onChange={(e) => set("ai.fallback_model", e.target.value)} aria-label="Fallback model" />
      <span className="small muted">Now: {o.fallback.effective || "none"}</span></label>
    <label>Monthly budget (USD, 0 = no cap) <SourceChip source={b.source} />
      <input type="number" min={0} step="1" value={d["ai.monthly_budget_usd"]} disabled={off} onChange={(e) => set("ai.monthly_budget_usd", e.target.value)} aria-label="Monthly budget in USD" />
      <span className="small muted">Spent this month: <b>{usd(b.spent_usd_month)}</b>{b.cap_usd > 0 ? ` of ${usd(b.cap_usd)}` : ""}{" "}
        <span className={`chip ${b.state === "ok" ? "ok" : b.state === "warning" ? "warn" : "bad"}`}>{b.state === "ok" ? "within budget" : b.state === "warning" ? "near the cap" : "cap reached"}</span></span></label>
  </div>);
}

function RoleModels({ o, d, set, off }: { o: AiOverview; d: Draft; set: (k: string, v: string) => void; off: boolean }) {
  return (<div className="admin-tablewrap"><table className="admin-table"><thead><tr><th>Job</th><th>Model in use</th><th>Source</th><th>Change to (empty = environment)</th></tr></thead>
    <tbody>{o.roles.map((r) => (<tr key={r.role}><td>{ROLE_NAMES[r.role] || r.role}<div className="small muted mono">{r.role}</div></td>
      <td className="mono">{r.effective || <span className="muted">not set</span>}{!r.available && <span className="chip grey">not reachable</span>}</td>
      <td><SourceChip source={r.source} /></td>
      <td><input value={d[`ai.model.${r.role}`] ?? ""} disabled={off} placeholder={r.environment || "model name"} aria-label={`Model for ${ROLE_NAMES[r.role] || r.role}`}
        onChange={(e) => set(`ai.model.${r.role}`, e.target.value)} /></td></tr>))}</tbody></table></div>);
}

function SettingsCard({ o, reload }: { o: AiOverview; reload: () => void }) {
  const { readOnly } = useAdmin();
  const [d, setD] = useState<Draft>(() => draftOf(o));
  const save = useSaveAi(reload);
  const set = (k: string, v: string) => setD((x) => ({ ...x, [k]: v }));
  const start = draftOf(o);
  const changes = Object.entries(d).filter(([k, v]) => v !== start[k])
    .map(([k, v]): [string, unknown] => [k, k === "ai.monthly_budget_usd" ? Number(v) || 0 : v]);
  return (<Card title="AI settings">
    {readOnly && <p className="small muted">You have read-only access, so these settings cannot be changed here.</p>}
    <ModeAndBudget o={o} d={d} set={set} off={readOnly} />
    <h3>Model for each job</h3><RoleModels o={o} d={d} set={set} off={readOnly} />
    <h3>Provider keys</h3>
    <p className="row">{o.keys.map((k) => <span key={k.name} className={`chip ${k.state === "present" ? "ok" : "grey"}`} title={k.where || "not set"}>
      {k.name}: {k.state}</span>)}</p>
    <p className="small muted">Keys are never shown. Set them in the environment or as console secrets.</p>
    <div className="row"><button type="button" disabled={readOnly || !changes.length} onClick={() => save(changes)}>Save AI settings</button>
      {changes.length > 0 && <button type="button" className="ghost" onClick={() => setD(start)}>Undo changes</button>}</div>
  </Card>);
}

function UsageCard({ o }: { o: AiOverview }) {
  const cols: Col<AiOverview["usage_this_month"][number]>[] = [["Model", (r) => <span className="mono">{r.model}</span>], ["Calls", (r) => r.calls, "num"],
    ["Tokens in", (r) => r.tokens_in.toLocaleString(), "num"], ["Tokens out", (r) => r.tokens_out.toLocaleString(), "num"], ["Cost", (r) => usd(r.cost_usd, 4), "num"]];
  return <Card title="Use this month by model"><UsageRows rows={o.usage_this_month} cols={cols} /></Card>;
}

const CALL_COLS: Col<AiCall>[] = [
  ["Time", (r) => <span className="small">{when(r.at)}</span>], ["Agent", (r) => r.agent], ["User", (r) => r.user], ["Project", (r) => r.project || ""],
  ["Model", (r) => <span className="mono">{r.model}</span>], ["Tokens", (r) => `${r.tokens_in} / ${r.tokens_out}`, "num"], ["Cost", (r) => usd(r.cost_usd, 4), "num"],
  ["Time taken", (r) => (r.latency_ms != null ? `${r.latency_ms} ms` : ""), "num"],
  ["Result", (r) => <span className={`chip ${STATUS_TONE[r.status] || "grey"}`} title={r.error || undefined}>{r.status}</span>],
];

function CallLog() {
  const [q, setQ] = useState("");
  const [f, setF] = useState<Filters>({ model: "", status: "", date_from: "", date_to: "" });
  const filters = { ...f, q };
  const { data, err, pager } = useServerPage<AiCallsPage>("/ai/calls", filters);
  const pick = (k: string) => (v: string) => setF((x) => ({ ...x, [k]: v }));
  return (<Card title="AI call log">
    <div className="admin-filters"><SearchBox onSearch={setQ} placeholder="Search purpose, model, user, project or error" />
      <Pick label="Model" value={f.model} onChange={pick("model")} options={[["", "All"], ...(data?.models ?? []).map((m): [string, string] => [m, m])]} />
      <Pick label="Result" value={f.status} onChange={pick("status")} options={[["", "All"], ["ok", "OK"], ["failed", "Failed"], ["blocked", "Blocked"], ["cached", "Cached"]]} />
      <label className="admin-pick"><span>From</span><input type="date" value={f.date_from} onChange={(e) => pick("date_from")(e.target.value)} aria-label="From date" /></label>
      <label className="admin-pick"><span>To</span><input type="date" value={f.date_to} onChange={(e) => pick("date_to")(e.target.value)} aria-label="To date" /></label>
      <span className="grow" /><ExportLink path="/ai/calls/export" filters={filters} /></div>
    <ServerList data={data} err={err} cols={CALL_COLS} rowKey={(r) => r.id} empty="No AI calls match." pager={pager} /></Card>);
}

const DECISION_COLS: Col<AiDecision>[] = [
  ["Time", (r) => <span className="small">{when(r.at)}</span>], ["Project", (r) => r.project || ""], ["Type", (r) => r.type.replace(/_/g, " ")],
  ["About", (r) => r.subject], ["AI suggested", (r) => r.recommended || ""], ["Chosen", (r) => r.chosen || ""],
  ["Decided by", (r) => r.decided_by || ""], ["Status", (r) => <span className={`chip ${r.status === "pending" ? "warn" : "grey"}`}>{r.status === "pending" ? "waiting" : r.status === "done" ? "decided" : r.status.toLowerCase()}</span>], ["Reason", (r) => <span className="small">{r.reason || ""}</span>],
];

function Decisions() {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const { data, err, pager } = useServerPage<PageOf<AiDecision>>("/ai/decisions", { q, status });
  return (<Card title="AI-assisted decisions">
    <div className="admin-filters"><SearchBox onSearch={setQ} placeholder="Search type, choice, person or project" />
      <Pick label="Status" value={status} onChange={setStatus} options={[["", "All"], ["pending", "Waiting for a person"], ["done", "Decided"], ["STALE", "Out of date"]]} /></div>
    <ServerList data={data} err={err} cols={DECISION_COLS} rowKey={(r) => r.id} empty="No decisions match." pager={pager} /></Card>);
}

export function AiPage() {
  const [o, err, reload] = useLoad(() => adminApi<AiOverview>("/ai/overview"), []);
  return (<><PageHead title="AI usage & logs" sub="Advanced model settings, this month's use by model, and every AI call. Day-to-day switches are under AI control." />
    {err ? <p className="err">Could not load the AI settings.</p> : !o ? <p className="muted">Loading…</p>
      : <><SettingsCard key={JSON.stringify(draftOf(o))} o={o} reload={reload} /><UsageCard o={o} /></>}
    <CallLog /><Decisions /></>);
}

function UsageRows<T extends { model: string }>({ rows, cols }: { rows: T[]; cols: Col<T>[] }) {
  const pg = useClientPage(rows);
  return <><PagedTable rows={pg.rows} cols={cols} rowKey={(r) => r.model} empty="No AI calls this month." />{pg.pager}</>;
}
