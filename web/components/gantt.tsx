"use client";
/** F-05: the project critical path, explained in plain words. Three headline answers (planned finish, realistic finish,
 *  which item drives the delay), a finish line that shows the gap between them, then one row per item: must be on site
 *  by, planned arrival, spare time (or how late it is), the delay it causes, and a bar showing the same thing. */
import { api } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import { niceDate } from "@/lib/humanize";
import { CpmNode, CriticalPath } from "@/lib/types";
import { Icon, IconName } from "./icons";
import { Badge } from "./x";
import { Tip } from "./ui";

const DAY_MS = 864e5;
const LATE_SLACK = 0.5;
const PAD = 1.06;

const addDays = (iso: string, d: number) => new Date(new Date(iso).getTime() + Math.round(d) * DAY_MS).toISOString().slice(0, 10);
const whole = (x: number) => Math.round(x);
const daysBetween = (a?: string | null, b?: string | null) => (a && b ? Math.round((new Date(b).getTime() - new Date(a).getTime()) / DAY_MS) : null);
const pct = (d: number, max: number) => `${Math.min(100, Math.max(0, (d / max) * 100))}%`;

interface Row { n: CpmNode; critical: boolean; delay: number; lateBy: number }

const toneOf = (r: Row) => (r.lateBy > 0 ? "bad" : whole(r.n.total_float) <= 0 ? "warn" : "ok");

/** Spare time (or lateness) as words: "34 days spare", "No spare time", "20 days too late". */
function Margin({ r }: { r: Row }) {
  const { t } = useApp();
  if (r.lateBy > 0) return <Badge tone="crit">{whole(r.lateBy)} {t("days too late")}</Badge>;
  const f = whole(r.n.total_float);
  if (f <= 0) return <Badge tone="attn">{t("No spare time")}</Badge>;
  return <Badge tone="ok">{f} {t(f === 1 ? "day spare" : "days spare")}</Badge>;
}

/** One item as a bar from the project start to its planned arrival; the tick is the date it must be on site by. */
function ItemBar({ r, max }: { r: Row; max: number }) {
  const { t } = useApp();
  return (
    <div className={`cp2-bar ${toneOf(r)}`} aria-hidden="true" title={t("Bar: until planned arrival. Line: must be on site by.")}>
      <span className="cp2-fill" style={{ width: pct(r.n.planned_arrival, max) }} />
      <span className="cp2-due" style={{ left: pct(r.n.late_start, max) }} />
    </div>);
}

interface Answer { icon: IconName; hue: string; k: string; v: string; s: React.ReactNode }

function answers(cp: CriticalPath, top: CriticalPath["ranking"][number] | undefined, t: (k: string) => string, locale: string): Answer[] {
  const slip = daysBetween(cp.cpm.finish_date, cp.mc?.finish_p80_date);
  return [
    { icon: "flag", hue: "green", k: t("If everything arrives as planned"), v: niceDate(cp.cpm.finish_date, locale), s: t("the project finishes on this date") },
    ...(cp.mc?.finish_p80_date ? [{ icon: "clock" as IconName, hue: "rose", k: t("Allowing for realistic delays"), v: niceDate(cp.mc.finish_p80_date, locale),
      s: <>{slip && slip > 0 ? <><b>{slip} {t("days later")}</b> · </> : null}{t("8 in 10 chance of finishing by then")}
        <Tip text={t("8 out of 10 simulated outcomes finish on or before this date (the P80 finish), using each supplier's real delivery history.")} /></> }] : []),
    ...(top ? [{ icon: "alert" as IconName, hue: "amber", k: t("What is causing it"), v: top.item,
      s: <>{t("its delivery alone pushes the end date by about")} <b>{whole(top.delay_caused_days)} {t("days")}</b></> }] : []),
  ];
}

/** The finish line: project start, planned finish and realistic finish on one track; the gap between them is the risk. */
function FinishLine({ cp }: { cp: CriticalPath }) {
  const { t, locale } = useApp();
  const plan = cp.cpm.finish_days ?? daysBetween(cp.start_date, cp.cpm.finish_date) ?? 0;
  const real = cp.mc?.finish_p80_days ?? daysBetween(cp.start_date, cp.mc?.finish_p80_date) ?? plan;
  const max = Math.max(plan, real, 1) * PAD;
  return (
    <div className="cp2-line" role="img" aria-label={`${t("Planned finish")} ${niceDate(cp.cpm.finish_date, locale)}; ${t("realistic finish")} ${niceDate(cp.mc?.finish_p80_date, locale)}`}>
      <div className="cp2-track">
        <span className="cp2-plan" style={{ width: pct(plan, max) }} />
        {real > plan && <span className="cp2-slip" style={{ left: pct(plan, max), width: `calc(${pct(real, max)} - ${pct(plan, max)})` }} />}
        <span className="cp2-pin ok" style={{ left: pct(plan, max) }}><Icon name="flag" size={11} /></span>
        {real > plan && <span className="cp2-pin bad" style={{ left: pct(real, max) }}><Icon name="clock" size={11} /></span>}
      </div>
      <div className="cp2-ticks"><span>{t("Start")} · {niceDate(cp.start_date, locale)}</span>
        <span className="ok" style={{ left: pct(plan, max) }}>{t("Planned")}</span>
        {real > plan && <span className="bad" style={{ left: pct(real, max) }}>{t("Realistic")}</span>}</div>
    </div>);
}

function rowsOf(cp: CriticalPath | undefined): Row[] {
  if (!cp) return [];
  const critical = new Set(cp.cpm.critical_path);
  const delay = Object.fromEntries(cp.ranking.map((r) => [r.item, r.delay_caused_days]));
  return cp.cpm.nodes.map((n) => ({ n, critical: critical.has(n.code), delay: Number(delay[n.code] || 0),
    lateBy: n.planned_arrival > n.late_start + LATE_SLACK ? n.planned_arrival - n.late_start : 0 }))
    .sort((a, b) => b.delay - a.delay || a.n.total_float - b.n.total_float);
}

function ItemTable({ cp, rows }: { cp: CriticalPath; rows: Row[] }) {
  const { t, locale } = useApp();
  const max = Math.max(1, ...rows.map((r) => Math.max(r.n.planned_arrival, r.n.late_start))) * PAD;
  return (
    <div className="tablewrap" tabIndex={0}><table className="x-table cp-table">
      <thead><tr><th>{t("Item")}</th><th>{t("Must be on site by")}</th><th>{t("Planned arrival")}</th><th>{t("Spare time")}</th>
        <th className="num">{t("Delay it causes")}</th><th className="cp-col">{t("Timeline")}<span className="cp-key"><i className="arr" />{t("until arrival")} <i className="due" />{t("must be on site")}</span></th></tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.n.code} className={r.critical ? "cp-crit" : ""}>
          <td><span className="cp2-item"><b>{r.n.code}</b>{r.critical && <span className="chip nodot bad">{t("Critical")}</span>}</span></td>
          <td className="nowrap">{niceDate(r.n.latest_arrival_date || addDays(cp.start_date, r.n.late_start), locale)}</td>
          <td className="nowrap">{niceDate(addDays(cp.start_date, r.n.planned_arrival), locale)}</td>
          <td><Margin r={r} /></td>
          <td className="num">{r.delay > 0 ? <b className="tone-bad">+{whole(r.delay)} {t("days")}</b> : <span className="muted">{t("None")}</span>}</td>
          <td className="cp-col"><ItemBar r={r} max={max} /></td>
        </tr>))}</tbody>
    </table></div>);
}

/** The critical-path panel on the equipment tracker. Renders nothing when no item has a lead-time estimate. */
export function CriticalPathPanel({ projectId, tick }: { projectId: string; tick: number }) {
  const { t, locale } = useApp();
  const [cp, err] = useLoad(() => api<CriticalPath>(`/projects/${projectId}/critical-path`), [projectId, tick]);
  const rows = rowsOf(cp ?? undefined);
  if (err || !cp || !cp.cpm.nodes.length) return null;
  const top = cp.ranking.filter((r) => r.delay_caused_days > 0)[0];
  const slip = daysBetween(cp.cpm.finish_date, cp.mc?.finish_p80_date) ?? 0;
  return (
    <section className="x-card cp2" id="critical-path" aria-labelledby="cp-h">
      <header className="cp2-head"><span className="cp2-ic"><Icon name="flag" size={17} /></span>
        <div className="u-min0"><h2 id="cp-h">{t("Will the project finish on time?")}</h2>
          <p>{t("The critical path: the items with no spare time. If one of them arrives late, the whole project finishes late.")}</p></div>
        {slip > 0 ? <span className="chip nodot bad"><Icon name="alert" size={12} />{t("Likely late by")} {slip} {t("days")}</span>
          : <span className="chip nodot ok"><Icon name="check" size={12} />{t("On time")}</span>}</header>
      <ul className="cp-verdict cp2-ans">{answers(cp, top, t, locale).map((a) => (
        <li key={a.k} className={`hue-${a.hue}`}><span className="cp2-aic"><Icon name={a.icon} size={15} /></span>
          <div className="u-min0"><span className="cp-k">{a.k}</span><b className="cp2-v">{a.v}</b><span className="cp2-s">{a.s}</span></div></li>))}</ul>
      <FinishLine cp={cp} />
      <ItemTable cp={cp} rows={rows} />
      {(cp.excluded || []).length > 0 && <p className="x-foot-note">{t("Not included yet (no delivery estimate)")}: {(cp.excluded || []).map((e) => e.code).join(", ")}</p>}
    </section>);
}
