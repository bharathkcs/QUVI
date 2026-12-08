"use client";
/** Console Overview: the dashboard (KPIs, charts, agent table, health, alerts, activity) from one /admin/dashboard call. */
import { useState } from "react";
import { useLoad } from "@/lib/app";
import type { AdminDashboard, DashAgent } from "@/lib/types";
import { BarChart, Legend, LineChart, Meter, ShareBars, Spark } from "./charts";
import { adminApi, Card, Chip, Empty, PageHead, Tone } from "./common";
import { when } from "./paged";

const C = { sky: "var(--c-sky)", violet: "var(--c-violet)", rose: "var(--c-rose)", amber: "var(--c-amber)", teal: "var(--c-teal)", ok: "var(--ok)", iris: "var(--c-iris)" };
const RANGES: [number, string][] = [[7, "7 days"], [14, "14 days"], [30, "30 days"]];
const usd = (n: number) => `$${n.toFixed(n < 10 ? 2 : 0)}`;
const ms = (n: number | null | undefined) => (n == null ? "—" : n >= 1000 ? `${(n / 1000).toFixed(1)} s` : `${n} ms`);

export function Tile({ label, value, sub, color, trend }: { label: string; value: string | number; sub?: string; color: string; trend?: number[] }) {
  return (<div className="adm-tile" style={{ ["--tc" as string]: color }}><span className="adm-tile-l">{label}</span><b className="adm-tile-v">{value}</b>
    <span className="adm-tile-s">{sub}</span>{trend && <Spark values={trend} color={color} />}</div>);
}

function Kpis({ d }: { d: AdminDashboard }) {
  const k = d.kpis, s = d.series;
  const budget = k.budget_usd ? `${Math.round((100 * k.cost_month_usd) / k.budget_usd)}% of ${usd(k.budget_usd)}` : "no budget set";
  return (<div className="adm-tiles">
    <Tile label="Projects" value={k.projects} sub={`${k.items} items`} color={C.sky} />
    <Tile label="Active users today" value={k.active_users_today} sub={`${k.users} registered`} color={C.violet} />
    <Tile label="Agent runs today" value={k.runs_today} sub={k.failed_runs_today ? `${k.failed_runs_today} failed` : "none failed"} color={C.teal} trend={s.runs} />
    <Tile label="Open alerts" value={k.open_alerts} sub={`${k.pending_decisions} decisions waiting`} color={C.amber} />
    <Tile label="AI cost this month" value={usd(k.cost_month_usd)} sub={budget} color={C.iris} trend={s.cost_usd} />
    <Tile label="Avg response (24 h)" value={ms(k.avg_response_ms)} sub={`${s.requests.reduce((a, b) => a + b, 0)} requests`} color={C.rose} trend={s.avg_ms} /></div>);
}

function Alerts({ d }: { d: AdminDashboard }) {
  if (!d.alerts.length) return <div className="adm-allclear"><Chip tone="ok">All clear</Chip> <span className="small">Nothing needs attention right now.</span></div>;
  return (<ul className="adm-alerts">{d.alerts.map((a) => (<li key={a.title} className={a.level}><div><b>{a.title}</b><div className="small muted">{a.hint}</div></div>
    <a className="btn sm ghost" href={`#${a.page}`}>Open</a></li>))}</ul>);
}

function Charts({ d }: { d: AdminDashboard }) {
  const s = d.series;
  const ok = s.runs.map((v, i) => v - s.failed_runs[i]);
  return (<div className="adm-grid2">
    <Card title="Agent runs per day"><BarChart days={s.days} label="Agent runs per day" series={[{ label: "ok", color: C.sky, values: ok }, { label: "failed", color: C.rose, values: s.failed_runs }]} />
      <Legend items={[{ label: "Succeeded", color: C.sky }, { label: "Failed", color: C.rose }]} /></Card>
    <Card title="AI cost per day (USD)"><LineChart days={s.days} values={s.cost_usd} color={C.violet} label="AI cost per day" unit=" USD" floor={0.03} />
      <p className="small muted">{s.llm_calls.reduce((a, b) => a + b, 0)} calls, {s.tokens.reduce((a, b) => a + b, 0).toLocaleString()} tokens in this period.</p></Card>
    <Card title="Tokens per day"><BarChart days={s.days} label="Tokens per day" series={[{ label: "tokens", color: C.iris, values: s.tokens }]} /></Card>
    <Card title="Requests per day"><BarChart days={s.days} label="Requests per day" series={[{ label: "requests", color: C.teal, values: s.requests }]} /></Card></div>);
}

function Answers({ d }: { d: AdminDashboard }) {
  const o = d.answers.outcomes, g = d.answers.gates;
  return (<div className="adm-grid2">
    <Card title={`Answer outcomes (${d.answers.questions} questions)`}><ShareBars empty="No questions asked in this period." parts={[
      { label: "Verified", value: o.verified, color: C.ok, hint: "Every claim matched a source" }, { label: "Partly verified", value: o.partial, color: C.amber, hint: "Some claims were removed" },
      { label: "Abstained", value: o.abstained, color: C.sky, hint: "Not enough in the documents" }, { label: "Refused", value: o.refused, color: C.rose, hint: "Action or instruction in the question" }]} /></Card>
    <Card title="Trust checks on answers"><ShareBars empty="No answers checked in this period." parts={[
      { label: "Claims kept (citation and number checked)", value: g.claims_kept, color: C.ok }, { label: "Claims removed (failed the check)", value: g.claims_removed, color: C.amber },
      { label: "Injection refused", value: g.injection_refused, color: C.rose }, { label: "Action refused", value: g.action_refused, color: C.violet },
      { label: "Output blocked", value: g.output_refused, color: C.rose }]} /></Card></div>);
}

const RATE_TONE = (r: number | null): Tone => (r == null ? "grey" : r >= 0.95 ? "ok" : r >= 0.8 ? "warn" : "bad");
const MODE_TONE = (m: string): Tone => (m === "enabled" ? "ok" : m === "disabled" ? "bad" : "warn");

function AgentTable({ rows, days }: { rows: DashAgent[]; days: number }) {
  return (<div className="admin-tablewrap"><table className="admin-table"><thead><tr><th>Agent</th><th>State</th><th>Last run</th><th className="num">Runs ({days} d)</th>
    <th className="num">Success</th><th className="num">Avg time</th><th className="num">Waiting on you</th></tr></thead><tbody>{rows.map((a) => (
    <tr key={a.code}><td><b>{a.name}</b></td><td><Chip tone={MODE_TONE(a.mode)}>{a.mode}</Chip></td><td className="small">{a.last_run ? when(a.last_run) : "never"}</td>
      <td className="num">{a.runs}</td><td className="num">{a.success_rate == null ? "—" : <Chip tone={RATE_TONE(a.success_rate)}>{Math.round(a.success_rate * 100)}%</Chip>}</td>
      <td className="num">{ms(a.avg_latency_ms)}</td><td className="num">{a.pending_handoffs || "—"}</td></tr>))}</tbody></table></div>);
}

function HealthRow({ label, tone, value }: { label: string; tone: Tone; value: string }) {
  return <div className="adm-hrow"><span className={`adm-dot ${tone}`} aria-hidden="true" /><span>{label}</span><span className="small muted">{value}</span></div>;
}

function Health({ d }: { d: AdminDashboard }) {
  const h = d.health, ob = h.outbox;
  const store = typeof h.storage === "string" ? h.storage : JSON.stringify(h.storage);
  const storeOk = /ok|true|ready/i.test(store) && !/error/i.test(store);
  return (<div className="adm-health">
    <HealthRow label="Database" tone={h.database === "ok" ? "ok" : "bad"} value={h.database} />
    <HealthRow label="Scheduler" tone={h.scheduler === "on" ? "ok" : "warn"} value={h.scheduler === "on" ? `on, last step ${h.last_conductor_step ? when(h.last_conductor_step) : "none yet"}` : "off on this server"} />
    <HealthRow label="Job queue" tone={ob.failed ? "bad" : ob.pending ? "warn" : "ok"} value={`${ob.pending} waiting, ${ob.failed} failed, ${ob.done} done`} />
    <HealthRow label="AI provider" tone={h.llm.reachable ? "ok" : "warn"} value={h.llm.reachable ? `mode ${h.llm.mode}${h.llm.model_in_use ? `, ${h.llm.model_in_use}` : ""}` : `mode ${h.llm.mode}: using plain extraction`} />
    <HealthRow label="Storage" tone={storeOk ? "ok" : "warn"} value={store.slice(0, 60)} /></div>);
}

function Activity({ d }: { d: AdminDashboard }) {
  if (!d.activity.length) return <Empty>No changes have been made in the console yet.</Empty>;
  return (<ul className="adm-feed" tabIndex={0} aria-label="Recent console activity">{d.activity.map((a) => (<li key={a.id}><span className="adm-feed-dot" aria-hidden="true" /><div><span className="mono small">{a.action}</span> <span className="small">{a.target}</span>
    <div className="small muted">{a.actor} · {when(a.at)}</div></div></li>))}</ul>);
}

export function Overview() {
  const [days, setDays] = useState(14);
  const [d, err, reload] = useLoad(() => adminApi<AdminDashboard>(`/dashboard?days=${days}`), [days]);
  const head = (<PageHead title="Overview" sub={d ? `Updated ${when(d.generated_at)}` : "Loading the dashboard…"}>
    <select className="u-w-auto" value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label="Period">{RANGES.map(([v, l]) => <option key={v} value={v}>Last {l}</option>)}</select>
    <button type="button" className="ghost" onClick={reload}>Refresh</button></PageHead>);
  if (err) return <>{head}<p className="err" role="alert">Could not load the dashboard.</p></>;
  if (!d) return <>{head}<p className="muted">Loading…</p></>;
  return (<>{head}<Kpis d={d} />
    <Card title="Needs attention"><Alerts d={d} />{d.kpis.budget_usd > 0 && <div className="adm-budget"><span className="small">AI budget this month</span><Meter value={d.kpis.cost_month_usd} cap={d.kpis.budget_usd} /></div>}</Card>
    <Charts d={d} /><Answers d={d} />
    <Card title="Agents"><AgentTable rows={d.agents} days={d.days} /></Card>
    <div className="adm-grid2"><Card title="System health"><Health d={d} /></Card><Card title="Recent console activity"><Activity d={d} /></Card></div></>);
}
