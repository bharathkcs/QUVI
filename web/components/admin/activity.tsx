"use client";
/** Console pages for the audit trail, usage analytics, system health and maintenance. */
import { useState } from "react";
import { useApp, useLoad } from "@/lib/app";
import { adminApi, Card, Chip, Empty, PageHead, Rec, text, useAdmin } from "./common";
import { Tile } from "./overview";
import { Col, PageOf, SearchBox, ServerList, useClientPage, useServerPage, when } from "./paged";
import { RankBars } from "./viz";
import type { AdminAccessRow, AdminAnalytics, AdminAuditRow, AdminHealth, AnalyticsGroup } from "@/lib/types";

interface FailedJob { id: string; event: string; attempts: number; error: string; at: string }

export function AuditTable({ rows, reload }: { rows: AdminAuditRow[]; reload: () => void }) {
  const { readOnly } = useAdmin();
  const { confirm, toast } = useApp();
  const revert = async (id: string) => {
    if (!(await confirm({ title: "Revert this change?", confirmLabel: "Revert" }))) return;
    await adminApi(`/audit/${id}/revert`, { method: "POST" }); toast("Reverted. Live in a few seconds."); reload();
  };
  return (<div className="admin-tablewrap"><table className="admin-table adm-fixed"><thead><tr><th>When</th><th>Who</th><th>Change</th><th>Before</th><th>After</th><th /></tr></thead><tbody>{rows.map((r) => (
    <tr key={r.id}><td className="small adm-nowrap">{when(r.at)}</td><td className="small">{r.actor}</td><td><span className="mono small adm-wrap">{r.action} {r.target}</span></td>
      <td><span className="small mono adm-clip" title={text(r.before)}>{text(r.before)}</span></td><td><span className="small mono adm-clip" title={text(r.after)}>{text(r.after)}</span></td>
      <td>{r.action === "config.set" && !r.reverted_by && !readOnly ? <button type="button" className="ghost sm" onClick={() => revert(r.id)}>Revert</button> : r.reverted_by ? <Chip>Reverted</Chip> : ""}</td></tr>))}
    {!rows.length && <tr><td colSpan={6}><Empty>No changes match.</Empty></td></tr>}</tbody></table></div>);
}

const ACCESS_COLS: Col<AdminAccessRow>[] = [["When", (x) => <span className="small">{when(x.at)}</span>], ["Page", (x) => <span className="mono small adm-wrap">{x.path}</span>],
  ["Result", (x) => <Chip tone={x.outcome === "ok" || x.outcome === "granted" ? "ok" : "warn"}>{x.outcome}</Chip>], ["From", (x) => <span className="small">{x.ip} · {x.os} · {x.browser}</span>]];

export function Audit() {
  const [q, setQ] = useState("");
  const log = useServerPage<PageOf<AdminAuditRow>>("/pages/audit", { q });
  const acc = useServerPage<PageOf<AdminAccessRow>>("/pages/access-log", {});
  return (<><PageHead title="Activity log" sub="Every change made in the console, with who made it. Setting changes can be reverted." />
    <Card><div className="admin-filters"><SearchBox onSearch={setQ} placeholder="Search who, action or setting" /></div>
      {log.err ? <p className="err" role="alert">Could not load the activity log.</p> : !log.data ? <p className="muted">Loading…</p>
        : <><AuditTable rows={log.data.items} reload={log.reload} />{log.pager}</>}</Card>
    <Card title="Console access log"><ServerList data={acc.data} err={acc.err} cols={ACCESS_COLS} rowKey={(x) => `${x.at}${x.path}`} empty="No access recorded." pager={acc.pager} /></Card></>);
}

/** A ranked breakdown, 10 a page. */
function Breakdown({ data, color }: { data: Rec; color: string }) {
  const rows = Object.entries(data).map(([name, n]) => ({ name, n: Number(n) || 0 })).sort((a, b) => b.n - a.n);
  const pg = useClientPage(rows);
  return <><RankBars rows={pg.rows} color={color} />{pg.pager}</>;
}

export function Analytics() {
  const [a] = useLoad(() => adminApi<AdminAnalytics>("/analytics/summary"), []);
  if (!a) return <p className="muted">Loading…</p>;
  const groups: [string, AnalyticsGroup][] = [["Operating system", "by_os"], ["Device", "by_device"], ["Browser", "by_browser"], ["Country", "by_country"], ["Who", "by_actor"], ["Events", "by_event"]];
  const hues = ["var(--c-iris)", "var(--c-teal)", "var(--c-violet)", "var(--c-amber)", "var(--c-sky)", "var(--c-pink)"];
  return (<><PageHead title="Usage analytics" sub="Traffic over the last 30 days."><a className="btn ghost" href="/api/v1/admin/analytics/export">Export CSV</a></PageHead>
    <div className="adm-tiles"><Tile label="Requests (30 days)" value={a.events.toLocaleString()} color="var(--c-iris)" /><Tile label="People" value={a.users} color="var(--c-violet)" />
      <Tile label="Live now" value={a.live_now} color="var(--ok)" /></div>
    <div className="adm-grid3">{groups.map(([t, k], i) => <Card key={k} title={t}><Breakdown data={a[k] || {}} color={hues[i % hues.length]} /></Card>)}</div>
    <p className="small muted">{a.geoip}</p></>);
}

const pct = (n: number) => `${(n * 100).toFixed(1)}%`;

/** Failed work and the scheduler log; `embedded` drops the page head and tiles when shown under the live status board. */
export function Health({ embedded = false }: { embedded?: boolean }) {
  const [h, , reload] = useLoad(() => adminApi<AdminHealth>("/health"), []);
  const jobs = useServerPage<PageOf<FailedJob>>("/pages/failed-jobs", {});
  const runs = useClientPage(h?.failed_runs || []);
  const { readOnly } = useAdmin();
  const { toast } = useApp();
  if (!h) return <p className="muted">Loading…</p>;
  const retry = async (id: string) => { try { await adminApi(`/jobs/${id}/retry`, { method: "POST" }); toast("Retried.", "ok"); jobs.reload(); reload(); } catch (e) { toast(e instanceof Error ? e.message : String(e), "bad"); } };
  return (<>{!embedded && <><PageHead title="System health" sub="Live checks, the last hour of traffic, failed work and what the scheduler did."><button type="button" className="ghost" onClick={reload}>Refresh</button></PageHead>
    <div className="adm-tiles"><Tile label="Database" value={String(h.database)} color="var(--ok)" /><Tile label="Storage" value={text(h.storage).slice(0, 18)} color="var(--c-sky)" />
      <Tile label="Requests (1 h)" value={h.requests_last_hour} color="var(--c-teal)" /><Tile label="Error rate" value={pct(h.error_rate)} color={h.error_rate > 0.02 ? "var(--bad)" : "var(--c-amber)"} />
      <Tile label="p95 response" value={h.p95_latency_ms == null ? "—" : `${h.p95_latency_ms} ms`} color="var(--c-violet)" /><Tile label="Failed runs" value={h.failed_runs.length} color="var(--c-rose)" /></div></>}
    <Card title="Failed background jobs"><ServerList data={jobs.data} err={jobs.err} rowKey={(j) => j.id} empty="No failed jobs." pager={jobs.pager} cols={[
      ["When", (j) => <span className="small">{when(j.at)}</span>], ["Event", (j) => <span className="mono small">{j.event}</span>], ["Tries", (j) => j.attempts, "num"],
      ["Error", (j) => <span className="small adm-clip" title={j.error}>{j.error}</span>], ["", (j) => (!readOnly ? <button type="button" className="ghost sm" onClick={() => retry(j.id)}>Retry</button> : null)]]} /></Card>
    <Card title="Failed agent runs">{h.failed_runs.length ? <><div className="admin-tablewrap"><table className="admin-table"><thead><tr><th>When</th><th>Agent</th><th>Subject</th></tr></thead><tbody>
      {runs.rows.map((r) => <tr key={r.id}><td className="small">{when(r.at)}</td><td>{r.agent}</td><td className="mono small adm-wrap">{r.subject}</td></tr>)}</tbody></table></div>{runs.pager}</> : <Empty>No failed runs.</Empty>}</Card>
    <Card title="What the scheduler did lately">{h.recent_conductor_steps.length ? <ul className="adm-feed" tabIndex={0} aria-label="Recent scheduler steps">{h.recent_conductor_steps.slice().reverse().map((s, i) => (
      <li key={i}><span className="adm-feed-dot" aria-hidden="true" /><div><span className="mono small">{s.event}</span> <span className="small">{s.action}: {s.outcome}</span><div className="small muted">{when(s.at)}</div></div></li>))}</ul>
      : <Empty>Nothing has run since the server started.</Empty>}</Card></>);
}

export function Maintenance() {
  const { readOnly, setKey } = useAdmin();
  const { confirm, toast } = useApp();
  const [url, setUrl] = useState("");
  const rotate = async () => {
    if (!(await confirm({ title: "Rotate now?", body: "You will be signed out of the console.", confirmLabel: "Rotate", danger: true }))) return;
    const r = await adminApi<{ new_url: string }>("/rotate-url", { method: "POST" }); setUrl(location.origin + r.new_url);
  };
  return (<><PageHead title="Maintenance" sub="Maintenance mode, caches, exports and the console address." /><Card><div className="row"><button type="button" disabled={readOnly} onClick={() => setKey("maintenance.on", true)}>Maintenance mode on</button>
    <button type="button" className="ghost" disabled={readOnly} onClick={() => setKey("maintenance.on", false)}>Off</button>
    <button type="button" className="ghost" disabled={readOnly} onClick={async () => { await adminApi("/cache/flush", { method: "POST" }); toast("Caches flushed."); }}>Flush caches</button>
    <a className="btn ghost" href="/api/v1/admin/config/export" download="config.json">Export configuration</a></div></Card>
    <Card title="Rotate admin URL"><p className="small">Issues a new console address, shows it once, and ends every admin session. The old address stops working.</p>
      <button type="button" className="danger" disabled={readOnly} onClick={rotate}>Rotate admin URL</button><p className="mono">{url}</p></Card></>);
}
