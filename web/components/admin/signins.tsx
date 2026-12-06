"use client";
/** Console page "Sign-ins & devices": who signed in, from where and on what device, with counts, filters and CSV export. */
import { useState } from "react";
import { Card } from "./common";
import { Col, ExportLink, Filters, PagedTable, PageOf, Pick, SearchBox, useServerPage, when } from "./paged";

interface SignIn { id: string; at: string; user: string; name: string | null; method: string; city: string; region: string; country: string;
  device: string; os: string; browser: string; ip: string | null }
interface SignInPage extends PageOf<SignIn> { counts: Record<string, Record<string, number>>; geoip: string }

const DAYS: [string, string][] = [["1", "Last 24 hours"], ["7", "Last 7 days"], ["30", "Last 30 days"], ["90", "Last 90 days"], ["365", "Last year"]];
const COUNT_GROUPS: [string, string][] = [["device", "Device"], ["os", "System"], ["country", "Country"]];
const IP_SHOWN = 15;
/** The server's label for an empty value; it cannot be filtered on. */
const UNKNOWN = "Unknown";

const COLS: Col<SignIn>[] = [
  ["User", (r) => <>{r.name || r.user}{r.name && <div className="small muted">{r.user}</div>}</>], ["Time", (r) => <span className="small">{when(r.at)}</span>],
  ["City", (r) => r.city], ["State", (r) => r.region], ["Country", (r) => r.country], ["Device", (r) => r.device], ["System", (r) => r.os],
  ["Browser", (r) => r.browser], ["IP", (r) => <span className="mono" title={r.ip || ""}>{(r.ip || "").slice(0, IP_SHOWN)}</span>],
];

const optionsOf = (counts: Record<string, number> | undefined): [string, string][] => [["", "All"], ...Object.keys(counts || {}).filter((k) => k !== UNKNOWN).map((k): [string, string] => [k, k])];

function Counts({ counts, pick }: { counts: SignInPage["counts"]; pick: (k: string, v: string) => void }) {
  return (<div className="admin-counts">{COUNT_GROUPS.map(([k, label]) => (
    <div key={k} className="admin-count-group"><span className="small muted">{label}</span>
      {Object.entries(counts[k] || {}).map(([v, n]) => v === UNKNOWN ? <span key={v} className="admin-count">{v} <b>{n}</b></span>
        : <button key={v} type="button" className="admin-count" onClick={() => pick(k, v)} title={`Show only ${v}`}>{v} <b>{n}</b></button>)}
      {!Object.keys(counts[k] || {}).length && <span className="small muted">none</span>}</div>))}</div>);
}

export function SignIns() {
  const [q, setQ] = useState("");
  const [f, setF] = useState<Filters>({ days: "30", device: "", os: "", country: "" });
  const filters = { ...f, q };
  const { data, err, pager } = useServerPage<SignInPage>("/analytics/sign-ins", filters);
  const pick = (k: string, v: string) => setF((x) => ({ ...x, [k]: v }));
  const noGeo = !!data && !data.geoip.toLowerCase().includes("is on");
  return (<><h1>Sign-ins & devices</h1>
    {noGeo && <p className="admin-note">Location unknown until GeoIP is set up. <span className="small muted">{data?.geoip}</span></p>}
    {data && <Card><Counts counts={data.counts} pick={pick} /></Card>}
    <Card title="Sign-ins">
      <div className="admin-filters"><SearchBox onSearch={setQ} placeholder="Search name, email or place" />
        <Pick label="Period" value={f.days} onChange={(v) => pick("days", v)} options={DAYS} />
        <Pick label="Device" value={f.device} onChange={(v) => pick("device", v)} options={optionsOf(data?.counts.device)} />
        <Pick label="System" value={f.os} onChange={(v) => pick("os", v)} options={optionsOf(data?.counts.os)} />
        <Pick label="Country" value={f.country} onChange={(v) => pick("country", v)} options={optionsOf(data?.counts.country)} />
        <span className="grow" /><ExportLink path="/analytics/sign-ins/export" filters={filters} /></div>
      {err ? <p className="err">Could not load the sign-ins.</p> : data ? <PagedTable rows={data.items} cols={COLS} rowKey={(r) => r.id} empty="No sign-ins match." /> : <p className="muted">Loading…</p>}
      {pager}</Card></>);
}
