"use client";
/** Console System > System health: a live status board. Every API is called on load (and every 30 s while open):
 *  alive / slow / down with the response time; each service; sessions, events and errors; API traffic by area;
 *  the server itself. The failed jobs, failed runs and scheduler log follow underneath. */
import { useEffect, useState } from "react";
import { useLoad } from "@/lib/app";
import { Health } from "./activity";
import { adminApi, Card, Empty, PageHead } from "./common";
import { Tile } from "./overview";
import { useClientPage, when } from "./paged";
import { duration, LivePill, LiveState, MiniBars } from "./viz";

interface Probe { name: string; path: string; state: LiveState; code: number | null; ms: number; error?: string }
interface Service { name: string; state: LiveState; detail: string }
interface Group { name: string; requests: number; errors: number; p95_ms: number; error_rate: number; state: LiveState; last: string | null }
interface Status {
  generated_at: string; overall: "operational" | "degraded" | "down"; apis: Probe[]; services: Service[];
  sessions: { live_now: number; active_30m: number; users_online: number };
  traffic: { groups: Group[]; per_5min: number[]; requests_hour: number; errors_hour: number; requests_day: number; events_day: number; events_hour: number;
    recent_errors: { at: string; path: string; status: number }[] };
  server: { uptime_s: number; python: string; platform: string; cpu_pct?: number; mem_pct?: number; rss_mb?: number; disk_pct?: number; threads?: number };
}

const REFRESH_MS = 30000;
const OVERALL: Record<Status["overall"], [string, string]> = {
  operational: ["All systems operational", "Every API answered and every core service is up."],
  degraded: ["Some systems need attention", "QUVI is running, but something below is slow or not working."],
  down: ["Something is down", "At least one API or core service is not answering. See the red rows below."],
};

function Banner({ s }: { s: Status }) {
  const up = s.apis.filter((p) => p.state === "up").length;
  const [title, sub] = OVERALL[s.overall];
  return (<div className={`adm-banner ${s.overall}`}><span className="adm-banner-dot" aria-hidden="true" />
    <div><b>{title}</b><div className="small">{sub}</div></div>
    <div className="adm-banner-side"><b>{up}/{s.apis.length}</b><span className="small">APIs alive</span></div>
    <div className="adm-banner-side"><b>{duration(s.server.uptime_s)}</b><span className="small">up since last restart</span></div></div>);
}

function ApiGrid({ apis }: { apis: Probe[] }) {
  return (<div className="adm-probes">{apis.map((p) => (
    <div key={p.path} className={`adm-probe ${p.state}`}><div className="adm-probe-top"><b>{p.name}</b><LivePill state={p.state} /></div>
      <span className="mono small">GET {p.path}</span>
      <span className="small muted">{p.code ? `HTTP ${p.code}` : p.error || "no answer"} · {p.ms} ms</span></div>))}</div>);
}

function Services({ rows }: { rows: Service[] }) {
  return (<div className="adm-svc">{rows.map((s) => (<div key={s.name} className="adm-svc-row"><b>{s.name}</b><LivePill state={s.state} /><span className="small muted">{s.detail}</span></div>))}</div>);
}

function Traffic({ s }: { s: Status }) {
  const t = s.traffic;
  const errs = useClientPage(t.recent_errors, 5);
  return (<div className="adm-grid2">
    <Card title="Requests in the last hour (per 5 minutes)"><MiniBars values={t.per_5min} color="var(--c-teal)" label="Requests per 5 minutes" />
      <p className="small muted">{t.requests_hour} requests, {t.errors_hour} server errors, {t.events_hour} page events in the last hour.</p></Card>
    <Card title="Latest server errors">{t.recent_errors.length ? <ul className="adm-feed" tabIndex={0} aria-label="Latest server errors">{errs.rows.map((e, i) => (
      <li key={i}><span className="adm-feed-dot bad" aria-hidden="true" /><div><span className="mono small adm-wrap">{e.status} {e.path}</span><div className="small muted">{when(e.at)}</div></div></li>))}</ul>
      : <Empty>No server errors in the last 24 hours.</Empty>}{errs.pager}</Card></div>);
}

function Groups({ rows: all }: { rows: Group[] }) {
  const { rows, pager } = useClientPage(all);
  if (!all.length) return <Empty>No API traffic in the last 24 hours.</Empty>;
  return (<><div className="admin-tablewrap"><table className="admin-table"><thead><tr><th>API area</th><th>State</th><th className="num">Requests (24 h)</th>
    <th className="num">Errors</th><th className="num">p95 time</th><th>Last call</th></tr></thead><tbody>{rows.map((g) => (
    <tr key={g.name}><td className="mono">/{g.name}</td><td><LivePill state={g.state} /></td><td className="num">{g.requests}</td>
      <td className="num">{g.errors ? `${g.errors} (${(g.error_rate * 100).toFixed(1)}%)` : "0"}</td><td className="num">{g.p95_ms} ms</td>
      <td className="small">{when(g.last)}</td></tr>))}</tbody></table></div>{pager}</>);
}

const pctTone = (n?: number) => (n == null ? "var(--c-sky)" : n >= 90 ? "var(--bad)" : n >= 75 ? "var(--c-amber)" : "var(--c-sky)");

function Server({ s }: { s: Status["server"] }) {
  return (<div className="adm-tiles">
    <Tile label="CPU" value={s.cpu_pct == null ? "—" : `${s.cpu_pct}%`} color={pctTone(s.cpu_pct)} />
    <Tile label="Memory" value={s.mem_pct == null ? "—" : `${s.mem_pct}%`} sub={s.rss_mb ? `QUVI uses ${s.rss_mb} MB` : undefined} color={pctTone(s.mem_pct)} />
    <Tile label="Disk" value={s.disk_pct == null ? "—" : `${s.disk_pct}%`} color={pctTone(s.disk_pct)} />
    <Tile label="Runtime" value={`Python ${s.python}`} sub={`${s.platform}${s.threads ? `, ${s.threads} threads` : ""}`} color="var(--c-violet)" /></div>);
}

export function SystemHealth() {
  const [tick, setTick] = useState(0);
  const [s, err] = useLoad(() => adminApi<Status>("/system/status"), [tick]);
  const reload = () => setTick((n) => n + 1);
  useEffect(() => { const id = setInterval(() => setTick((n) => n + 1), REFRESH_MS); return () => clearInterval(id); }, []);
  const head = (<PageHead title="System health" sub={s ? `Checked live ${when(s.generated_at)} · refreshes every 30 seconds` : "Checking every API…"}>
    <button type="button" className="ghost" onClick={reload}>Check now</button></PageHead>);
  if (err) return <>{head}<div className="adm-banner down"><span className="adm-banner-dot" aria-hidden="true" /><div><b>The status check itself failed</b>
    <div className="small">The server did not answer the console. It may be restarting or down.</div></div></div></>;
  if (!s) return <>{head}<p className="muted">Loading…</p></>;
  return (<>{head}<Banner s={s} />
    <div className="adm-tiles">
      <Tile label="Live sessions" value={s.sessions.live_now} sub="last 5 minutes" color="var(--ok)" />
      <Tile label="Active sessions" value={s.sessions.active_30m} sub="last 30 minutes" color="var(--c-teal)" />
      <Tile label="People online" value={s.sessions.users_online} sub="signed in" color="var(--c-violet)" />
      <Tile label="Requests (24 h)" value={s.traffic.requests_day.toLocaleString()} sub={`${s.traffic.requests_hour} in the last hour`} color="var(--c-iris)" />
      <Tile label="Events (24 h)" value={s.traffic.events_day.toLocaleString()} sub="page views and clicks" color="var(--c-amber)" />
      <Tile label="Errors (1 h)" value={s.traffic.errors_hour} sub="server errors" color={s.traffic.errors_hour ? "var(--bad)" : "var(--c-sky)"} /></div>
    <Card title="APIs, checked live"><ApiGrid apis={s.apis} /></Card>
    <div className="adm-grid2"><Card title="Services"><Services rows={s.services} /></Card><Card title="Server"><Server s={s.server} /></Card></div>
    <Traffic s={s} />
    <Card title="API traffic by area (last 24 hours)"><Groups rows={s.traffic.groups} /></Card>
    <Health embedded /></>);
}
