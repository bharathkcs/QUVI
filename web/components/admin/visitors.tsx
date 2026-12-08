"use client";
/** Console People > Visitors: who opened the site, from where (top cities, states, countries) and on what device,
 *  the sign-up funnel, visits per day and the latest visits. One /admin/visitors call. */
import { useState } from "react";
import { useLoad } from "@/lib/app";
import { BarChart, Legend } from "./charts";
import { adminApi, Card, Chip, PageHead } from "./common";
import { Tile } from "./overview";
import { Col, PageOf, Pick, SearchBox, ServerList, useServerPage, when } from "./paged";
import { Donut, duration, Funnel, Named, RankBars } from "./viz";

interface Visit { id: string; who: string; signed_in: boolean; last_seen: string; city: string | null; region: string | null; country: string | null;
  device: string | null; os: string | null; browser: string | null; pages: number; duration_s: number; entry: string | null }
interface VisitorsData {
  days: number; geoip: string;
  totals: { sessions: number; visitors: number; signed_in: number; anonymous: number; live_now: number; new_accounts: number; avg_duration_s: number; pages_per_session: number };
  funnel: { step: string; n: number }[];
  series: { days: string[]; sessions: number[]; signed_in: number[] };
  cities: Named[]; states: Named[]; countries: Named[]; devices: Named[]; os: Named[]; browsers: Named[]; entry_pages: Named[]; recent: Visit[];
}

const RANGES: [number, string][] = [[7, "Last 7 days"], [30, "Last 30 days"], [90, "Last 90 days"]];
const place = (v: Visit) => [v.city, v.region, v.country].filter(Boolean).join(", ") || "Unknown";

const COLS: Col<Visit>[] = [
  ["Last seen", (v) => <span className="small">{when(v.last_seen)}</span>],
  ["Who", (v) => (v.signed_in ? <b>{v.who}</b> : <Chip>Visitor</Chip>)],
  ["Location", (v) => place(v)],
  ["Device", (v) => <span className="small">{[v.device, v.os, v.browser].filter(Boolean).join(" · ") || "unknown"}</span>],
  ["Pages", (v) => v.pages, "num"],
  ["Time on site", (v) => duration(v.duration_s), "num"],
  ["Came in on", (v) => <span className="mono small">{v.entry || "/"}</span>],
];

export function Visitors() {
  const [days, setDays] = useState(30);
  const [d, err, reload] = useLoad(() => adminApi<VisitorsData>(`/visitors?days=${days}`), [days]);
  const head = (<PageHead title="Visitors" sub="Everyone who opened QUVI: landing page visitors and signed-in people, where they are and what they use.">
    <select className="u-w-auto" value={days} onChange={(e) => setDays(Number(e.target.value))} aria-label="Period">{RANGES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
    <button type="button" className="ghost" onClick={reload}>Refresh</button></PageHead>);
  if (err) return <>{head}<p className="err" role="alert">Could not load visitors.</p></>;
  if (!d) return <>{head}<p className="muted">Loading…</p></>;
  const t = d.totals;
  return (<>{head}
    <div className="adm-tiles">
      <Tile label="Visitors" value={t.visitors} sub={`${t.sessions} visits`} color="var(--c-iris)" trend={d.series.sessions} />
      <Tile label="Live now" value={t.live_now} sub="last 5 minutes" color="var(--ok)" />
      <Tile label="Signed-in visits" value={t.signed_in} sub={`${t.anonymous} anonymous`} color="var(--c-violet)" />
      <Tile label="New accounts" value={t.new_accounts} sub="in this period" color="var(--c-teal)" />
      <Tile label="Avg time on site" value={duration(t.avg_duration_s)} sub={`${t.pages_per_session} pages a visit`} color="var(--c-amber)" />
    </div>
    <div className="adm-grid2">
      <Card title="Conversion funnel"><Funnel steps={d.funnel} />
        <p className="small muted">From opening the site to asking the AI, over the chosen period.</p></Card>
      <Card title="Visits per day"><BarChart days={d.series.days} label="Visits per day" series={[
        { label: "anonymous", color: "var(--c-sky)", values: d.series.sessions.map((s, i) => Math.max(0, s - d.series.signed_in[i])) },
        { label: "signed in", color: "var(--c-violet)", values: d.series.signed_in }]} />
        <Legend items={[{ label: "Anonymous", color: "var(--c-sky)" }, { label: "Signed in", color: "var(--c-violet)" }]} /></Card>
    </div>
    <div className="adm-grid3">
      <Card title="Top cities"><RankBars rows={d.cities} color="var(--c-iris)" /></Card>
      <Card title="Top states and regions"><RankBars rows={d.states} color="var(--c-amber)" /></Card>
      <Card title="Countries"><RankBars rows={d.countries} color="var(--c-teal)" /></Card>
    </div>
    <div className="adm-grid3">
      <Card title="Devices"><Donut rows={d.devices} label="Devices" /></Card>
      <Card title="Operating systems"><Donut rows={d.os} label="Operating systems" /></Card>
      <Card title="Browsers"><Donut rows={d.browsers} label="Browsers" /></Card>
    </div>
    <Visits days={days} />
    <p className="small muted">{d.geoip} Locations come from the network address, so city and state are approximate.</p></>);
}

function Visits({ days }: { days: number }) {
  const [q, setQ] = useState("");
  const [who, setWho] = useState("");
  const { data, err, pager } = useServerPage<PageOf<Visit>>("/pages/visits", { q, who, days: String(days) });
  return (<Card title="All visits"><div className="admin-filters"><SearchBox onSearch={setQ} placeholder="Search city, state, country or email" />
    <Pick label="Who" value={who} options={[["", "Everyone"], ["signed_in", "Signed in"], ["visitor", "Anonymous visitors"]]} onChange={setWho} /></div>
    <ServerList data={data} err={err} cols={COLS} rowKey={(v) => v.id} empty="No visits yet. They appear as soon as someone opens the site." pager={pager} /></Card>);
}
