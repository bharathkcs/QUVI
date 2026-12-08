"use client";
/** Console pages for agents, features, rules and settings, and ML models. */
import { useState } from "react";
import { useApp, useLoad } from "@/lib/app";
import { adminApi, Card, Chip, PageHead, parseValue, Rec, text, useAdmin } from "./common";
import type { AdminDashboard } from "@/lib/types";
import { useSort, when } from "./paged";
import type { AdminAgent, ConfigSetting, MlModelCard } from "@/lib/types";

function SettingRow({ k, v }: { k: string; v: unknown }) {
  const { readOnly, setKey } = useAdmin();
  const [val, setVal] = useState(text(v));
  return (<label>{k}<div className="row"><input value={val} onChange={(e) => setVal(e.target.value)} disabled={readOnly} className="admin-w160" aria-label={k} />
    <button type="button" className="ghost" disabled={readOnly} onClick={() => { let x: unknown = val; try { x = JSON.parse(val); } catch { /* plain text */ } setKey(`${k}`, x); }}>Save</button></div></label>);
}

export function Agents() {
  const { readOnly, setKey } = useAdmin();
  const [a, , reload] = useLoad(() => adminApi<AdminAgent[]>("/agents"), []);
  const [dash] = useLoad(() => adminApi<AdminDashboard>("/dashboard?days=30"), []);
  if (!a) return <p className="muted">Loading…</p>;
  return (<><PageHead title="Agents" sub="How each agent has done in the last 30 days, and its settings." />
    {dash && <Card title="Status"><AgentStatus rows={dash.agents} /></Card>}
    {a.map((x) => (
    <Card key={x.code}><div className="row space"><b>{AGENT_PLAIN[x.code] ?? x.name}</b>
      <select className="u-w-auto" value={x.mode} disabled={readOnly} aria-label={`${x.name} mode`}
        onChange={async (e) => { if (!(await setKey(`agents.${x.code}.mode`, e.target.value))) reload(); else reload(); }}>
        {["enabled", "paused", "manual", "disabled"].map((m) => <option key={m}>{m}</option>)}</select></div>
      {Object.entries(x.settings).map(([k, v]) => <SettingRow key={k} k={k} v={v} />)}</Card>))}</>);
}

/** The user-facing modules, shown first: [flag, name, what switching it off does]. */
const AGENT_PLAIN: Record<string, string> = { A1: "Intake", A2: "Vendor trust", A3: "Bid leveling", A4: "Submittal check", A5: "Lead time", A6: "Global watch", A7: "Delivery risk", A8: "Alternatives", A9: "Vendor discovery" };

function AgentStatus({ rows }: { rows: AdminDashboard["agents"] }) {
  const { rows: sorted, Th } = useSort(rows, { name: (x) => x.name, runs: (x) => x.runs, rate: (x) => x.success_rate ?? -1, ms: (x) => x.avg_latency_ms ?? 0, wait: (x) => x.pending_handoffs });
  return (<div className="admin-tablewrap"><table className="admin-table"><thead><tr><Th k="name">Agent</Th><th>State</th><th>Last run</th><Th k="runs" cls="num">Runs</Th>
    <Th k="rate" cls="num">Success</Th><Th k="ms" cls="num">Avg time</Th><Th k="wait" cls="num">Waiting on you</Th></tr></thead><tbody>{sorted.map((x) => (
    <tr key={x.code}><td><b>{x.name}</b></td><td><Chip tone={x.mode === "enabled" ? "ok" : x.mode === "disabled" ? "bad" : "warn"}>{x.mode}</Chip></td>
      <td className="small">{x.last_run ? when(x.last_run) : "never"}</td><td className="num">{x.runs}</td>
      <td className="num">{x.success_rate == null ? "—" : `${Math.round(x.success_rate * 100)}%`}</td><td className="num">{x.avg_latency_ms == null ? "—" : `${x.avg_latency_ms} ms`}</td>
      <td className="num">{x.pending_handoffs || "—"}</td></tr>))}</tbody></table></div>);
}

const MODULES: [string, string, string][] = [
  ["packages", "Packages & bids", "Invite suppliers, compare bids and award. Off hides it from menus and Home."],
  ["items", "Equipment tracker", "When each item will arrive and what is at risk. Off hides it from menus and Home."],
  ["global_watch", "Alerts", "Disruptions on delivery routes (Global watch). Off hides the Alerts page."],
  ["ask_why", "Ask AI assistant", "The assistant that answers questions about a project, with sources."],
  ["supplier_check", "Upload / check supplier file", "The Home panel that checks a supplier file before you trust it."],
  ["bid_links", "Supplier portal", "Bid links that let suppliers upload their bids themselves."],
  ["supplier_search", "Supplier search", "Find new suppliers for a package (free company registers, plus AI web search if allowed in AI control)."],
  ["gmail_connect", "Connect your Gmail", "People can connect Gmail so supplier emails are read automatically. Set up under Connections → Gmail connect."],
  ["tour", "Guided tour", "The Tour button that walks a new user through the app."],
];

function FeatureSwitch({ k, label, hint, on, reload }: { k: string; label: string; hint?: string; on: boolean; reload: () => void }) {
  const { readOnly, setKey } = useAdmin();
  return (<div className="admin-switch-row"><div><b>{label}</b>{hint && <div className="small muted">{hint}</div>}</div>
    <span className={`chip ${on ? "ok" : "grey"}`}>{on ? "On" : "Off"}</span>
    <label className="switch"><input type="checkbox" checked={on} disabled={readOnly} aria-label={label}
      onChange={async (e) => { await setKey(`features.${k}`, e.target.checked); reload(); }} /><span /></label></div>);
}

export function Features() {
  const [f, , reload] = useLoad(() => adminApi<Record<string, boolean>>("/features"), []);
  if (!f) return <p className="muted">Loading…</p>;
  const moduleKeys = new Set(MODULES.map((m) => m[0]));
  const others = Object.entries(f).filter(([k]) => !moduleKeys.has(k));
  return (<><PageHead title="Features" sub="Switch whole parts of the app on or off for everyone." />
    <Card title="Modules"><p className="small muted">Switch a whole part of the app on or off for everyone.</p>
      {MODULES.map(([k, label, hint]) => <FeatureSwitch key={k} k={k} label={label} hint={hint} on={k === "supplier_search" || k === "gmail_connect" ? !!f[k] : f[k] !== false} reload={reload} />)}</Card>
    <Card title="Other features">{others.map(([k, v]) => <FeatureSwitch key={k} k={k} label={featureName(k)} on={!!v} reload={reload} />)}</Card></>);
}

function SettingField({ r, value }: { r: ConfigSetting; value: unknown }) {
  const { readOnly, setKey } = useAdmin();
  const { toast } = useApp();
  const init = r.type === "list" ? JSON.stringify(value, null, 1) : text(value);
  const [val, setVal] = useState(r.type === "bool" ? String(!!value) : init);
  const off = readOnly || !!r.locked;
  const save = () => { const p = parseValue(val, r.type); if (!p.ok) { toast("Not a valid value.", "bad"); return; } setKey(r.key, p.value); };
  const input = r.type === "text" || r.type === "list" ? <textarea rows={r.type === "list" ? 6 : 3} value={val} disabled={off} onChange={(e) => setVal(e.target.value)} aria-label={r.key} />
    : r.type === "enum" ? <select className="u-w-auto" value={val} disabled={off} onChange={(e) => setVal(e.target.value)} aria-label={r.key}>{(r.options ?? []).map((o) => <option key={o}>{o}</option>)}</select>
    : r.type === "bool" ? <select className="u-w-auto" value={val} disabled={readOnly} onChange={(e) => setVal(e.target.value)} aria-label={r.key}><option>true</option><option>false</option></select>
    : <input value={val} disabled={off} onChange={(e) => setVal(e.target.value)} aria-label={r.key} />;
  return (<label>{r.description} <span className="mono">{r.key}</span>{r.min != null ? <span className="small"> ({r.min}–{r.max})</span> : null}{r.locked ? " · locked by environment" : ""}
    <div className="row">{input}<button type="button" className="ghost" disabled={off} onClick={save}>Save</button></div></label>);
}

export function Settings() {
  const [d] = useLoad(async () => { const [reg, cfg] = await Promise.all([adminApi<ConfigSetting[]>("/config/registry"), adminApi<Rec>("/config")]); return { reg, cfg }; }, []);
  if (!d) return <p className="muted">Loading…</p>;
  const rows = d.reg.filter((r) => !r.key.startsWith("agents.") && !r.key.startsWith("features.") && r.category !== "Look and colours" && r.category !== "Admins");   // Colours has its own page
  const cats = [...new Set(rows.map((r) => r.category))];
  return (<><PageHead title="Rules and settings" sub="Thresholds and limits, grouped by area. Every save asks you to confirm." />{cats.map((c) => (
    <Card key={c} title={c}>{rows.filter((r) => r.category === c).map((r) => <SettingField key={r.key} r={r} value={d.cfg[r.key]} />)}</Card>))}</>);
}

/** A metric value in plain form: numbers to 3 places, empty as a dash, anything else as short text. */
const metric = (v: unknown): string => (v == null ? "—" : typeof v === "number" ? String(Math.round(v * 1000) / 1000) : typeof v === "boolean" ? (v ? "yes" : "no") : String(v));
const metricName = (k: string): string => k.replace(/_/g, " ");

/** Nested metric groups (a model variant's own scores) become one tile each, named "group · metric". */
function flatMetrics(m: Record<string, unknown>, prefix = ""): [string, unknown][] {
  return Object.entries(m || {}).flatMap(([k, v]): [string, unknown][] => {
    const key = prefix ? `${prefix} · ${k}` : k;
    return v && typeof v === "object" && !Array.isArray(v) ? flatMetrics(v as Record<string, unknown>, key) : [[key, Array.isArray(v) ? v.join(", ") : v]];
  });
}

function Metrics({ m }: { m: Record<string, unknown> }) {
  return (<dl className="adm-metrics">{flatMetrics(m).map(([k, v]) => (
    <div key={k}><dt title={k}>{metricName(k)}</dt><dd title={metric(v)}>{metric(v)}</dd></div>))}</dl>);
}

export function Models() {
  const { readOnly } = useAdmin();
  const { toast } = useApp();
  const [m, , reload] = useLoad(() => adminApi<MlModelCard[]>("/ml-models"), []);
  if (!m) return <p className="muted">Loading…</p>;
  const act = async (fn: () => Promise<unknown>) => { try { await fn(); reload(); } catch (e) { toast(e instanceof Error ? e.message : String(e), "bad"); } };
  return (<><PageHead title="ML models" sub="Trained models, whether they passed their quality gate, and which are in use." />{m.map((c) => (
    <Card key={c.name}><div className="adm-model-head"><b>{c.name}</b><span className="chip grey">v{c.version}</span><span className="grow" />
      <span className={`chip ${c.passed_gate ? "ok" : "bad"}`}>{c.passed_gate ? "Gate passed" : "Gate failed"}</span><span className={`chip ${c.active ? "ok" : "grey"}`}>{c.active ? "In use" : "Not in use"}</span></div>
      <Metrics m={c.metrics as Record<string, unknown>} /><p className="small muted adm-wrap">{c.limitations}</p>
      <div className="adm-actions"><button type="button" className="ghost sm" disabled={readOnly} onClick={() => act(() => adminApi(`/ml-models/${c.name}`, { method: "PATCH", body: { active: !c.active } }))}>{c.active ? "Deactivate" : "Activate"}</button>
        <button type="button" className="ghost sm" disabled={readOnly} onClick={() => act(() => adminApi(`/ml-models/${c.name}/retrain`, { method: "POST" }))}>Retrain</button></div></Card>))}</>);
}

const FEATURE_NAMES: Record<string, string> = {
  email_intake: "Email intake", alternatives: "Alternatives", what_if: "What if", demo_project: "Sample project",
  project_export: "Project export", sms: "SMS and WhatsApp alerts", voice: "Voice call alerts", analytics: "Usage analytics",
};
function featureName(k: string): string {
  const name = FEATURE_NAMES[k] ?? k.replace(/_/g, " ");
  return name.charAt(0).toUpperCase() + name.slice(1);
}
