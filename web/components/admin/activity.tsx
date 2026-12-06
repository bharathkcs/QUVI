"use client";
/** Console pages for the audit trail, usage analytics, system health and maintenance. */
import { useState } from "react";
import { useApp, useLoad } from "@/lib/app";
import { adminApi, Card, Kpi, KvTable, text, useAdmin } from "./common";
import type { AdminAccessRow, AdminAnalytics, AdminAuditRow, AdminHealth, AnalyticsGroup } from "@/lib/types";

export function AuditTable({ rows, reload }: { rows: AdminAuditRow[]; reload: () => void }) {
  const { readOnly } = useAdmin();
  const { confirm, toast } = useApp();
  const revert = async (id: string) => {
    if (!(await confirm({ title: "Revert this change?", confirmLabel: "Revert" }))) return;
    await adminApi(`/audit/${id}/revert`, { method: "POST" }); toast("Reverted. Live in a few seconds."); reload();
  };
  return (<table><thead><tr><th>When</th><th>Who</th><th>Change</th><th>Before</th><th>After</th><th /></tr></thead><tbody>{rows.map((r) => (
    <tr key={r.id}><td className="small">{r.at}</td><td className="small">{r.actor}</td><td className="mono">{r.action} {r.target}</td>
      <td className="small mono">{text(r.before)}</td><td className="small mono">{text(r.after)}</td>
      <td>{r.action === "config.set" && !r.reverted_by && !readOnly ? <button type="button" className="ghost" onClick={() => revert(r.id)}>Revert</button> : r.reverted_by ? "reverted" : ""}</td></tr>))}</tbody></table>);
}

export function Audit() {
  const [d, , reload] = useLoad(async () => { const [a, acc] = await Promise.all([adminApi<AdminAuditRow[]>("/audit"), adminApi<AdminAccessRow[]>("/access-log")]); return { a, acc }; }, []);
  if (!d) return <p className="muted">Loading…</p>;
  return (<><h1>Activity and audit</h1><Card><AuditTable rows={d.a} reload={reload} /></Card>
    <Card title="Console access log"><table><tbody>{d.acc.map((x, i) => <tr key={i}><td className="small">{x.at}</td><td className="mono">{x.path}</td><td>{x.outcome}</td>
      <td className="small">{x.ip} · {x.os} · {x.browser}</td></tr>)}</tbody></table></Card></>);
}

export function Analytics() {
  const [a] = useLoad(() => adminApi<AdminAnalytics>("/analytics/summary"), []);
  if (!a) return <p className="muted">Loading…</p>;
  const groups: [string, AnalyticsGroup][] = [["Operating system", "by_os"], ["Device", "by_device"], ["Browser", "by_browser"], ["Country", "by_country"], ["Who", "by_actor"], ["Events", "by_event"]];
  return (<><div className="row space"><h1>Usage analytics</h1><a className="btn ghost" href="/api/v1/admin/analytics/export">Export CSV</a></div>
    <p className="small muted">{a.geoip}</p>
    <div className="grid g3"><Kpi label="Requests (30 days)" value={a.events} /><Kpi label="People" value={a.users} /><Kpi label="Live now" value={a.live_now} /></div>
    <div className="grid g3">{groups.map(([t, k]) => <Card key={k} title={t}><KvTable data={a[k] || {}} /></Card>)}</div></>);
}

export function Health() {
  const [h] = useLoad(() => adminApi<AdminHealth>("/health"), []);
  if (!h) return <p className="muted">Loading…</p>;
  const steps = h.recent_conductor_steps.map((s) => `${s.at} ${s.event} ${s.action}: ${s.outcome}`).join("\n");
  return (<><h1>System health</h1><div className="grid g3"><Kpi label="Database" value={h.database} /><Kpi label="Storage" value={h.storage} />
    <Kpi label="Requests (1 h)" value={h.requests_last_hour} /><Kpi label="Error rate" value={h.error_rate} /><Kpi label="p95 latency (ms)" value={h.p95_latency_ms ?? "—"} />
    <Kpi label="Failed runs" value={h.failed_runs.length} /></div>
    <Card title="Recent conductor steps"><pre className="mono small admin-pre">{steps}</pre></Card></>);
}

export function Maintenance() {
  const { readOnly, setKey } = useAdmin();
  const { confirm, toast } = useApp();
  const [url, setUrl] = useState("");
  const rotate = async () => {
    if (!(await confirm({ title: "Rotate now?", body: "You will be signed out of the console.", confirmLabel: "Rotate", danger: true }))) return;
    const r = await adminApi<{ new_url: string }>("/rotate-url", { method: "POST" }); setUrl(location.origin + r.new_url);
  };
  return (<><h1>Maintenance</h1><Card><div className="row"><button type="button" disabled={readOnly} onClick={() => setKey("maintenance.on", true)}>Maintenance mode on</button>
    <button type="button" className="ghost" disabled={readOnly} onClick={() => setKey("maintenance.on", false)}>Off</button>
    <button type="button" className="ghost" disabled={readOnly} onClick={async () => { await adminApi("/cache/flush", { method: "POST" }); toast("Caches flushed."); }}>Flush caches</button>
    <a className="btn ghost" href="/api/v1/admin/config/export" download="config.json">Export configuration</a></div></Card>
    <Card title="Rotate admin URL"><p className="small">Issues a new console address, shows it once, and ends every admin session. The old address stops working.</p>
      <button type="button" className="danger" disabled={readOnly} onClick={rotate}>Rotate admin URL</button><p className="mono">{url}</p></Card></>);
}
