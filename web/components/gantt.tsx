"use client";
/** F-05: the project critical path, explained in plain words. A three-line verdict (planned finish, realistic finish,
 *  which item drives the delay), then one row per item: must be on site by, planned arrival, how much spare time it has
 *  (or how late it is), the delay it causes, and a small timeline bar that shows the same thing visually. */
import { api } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import { niceDate } from "@/lib/humanize";
import { CpmNode, CriticalPath } from "@/lib/types";
import { Badge } from "./x";
import { Tip } from "./ui";

const DAY_MS = 864e5;
const LATE_SLACK = 0.5;

const addDays = (iso: string, d: number) => new Date(new Date(iso).getTime() + Math.round(d) * DAY_MS).toISOString().slice(0, 10);
const whole = (x: number) => Math.round(x);
const daysBetween = (a?: string | null, b?: string | null) => (a && b ? Math.round((new Date(b).getTime() - new Date(a).getTime()) / DAY_MS) : null);

interface Row { n: CpmNode; critical: boolean; delay: number; lateBy: number }

/** Spare time (or lateness) as words: "34 days spare", "No spare time", "20 days too late". */
function Margin({ r }: { r: Row }) {
  const { t } = useApp();
  if (r.lateBy > 0) return <Badge tone="crit">{whole(r.lateBy)} {t("days too late")}</Badge>;
  const f = whole(r.n.total_float);
  if (f <= 0) return <Badge tone="attn">{t("No spare time")}</Badge>;
  return <span>{f} {t(f === 1 ? "day spare" : "days spare")}</span>;
}

/** A one-row timeline: the black tick is "must be on site by", the dot is the planned arrival. Grey = spare time,
 *  hatched black = arriving after the safe date. */
function MiniBar({ r, max }: { r: Row; max: number }) {
  const { t } = useApp();
  const pos = (d: number) => `${Math.min(100, Math.max(0, (d / max) * 100))}%`;
  const due = r.n.late_start, arr = r.n.planned_arrival;
  const lo = Math.min(due, arr), hi = Math.max(due, arr);
  return (
    <div className="cp-bar" aria-hidden="true" title={t("Tick: must be on site by. Dot: planned arrival.")}>
      <span className="cp-track" />
      <span className={`cp-gap ${r.lateBy > 0 ? "late" : ""}`} style={{ left: pos(lo), width: `calc(${pos(hi)} - ${pos(lo)})` }} />
      <span className="cp-due" style={{ left: pos(due) }} />
      <span className="cp-arr" style={{ left: pos(arr) }} />
    </div>);
}

function Verdict({ cp, top }: { cp: CriticalPath; top?: CriticalPath["ranking"][number] }) {
  const { t, locale } = useApp();
  const slip = daysBetween(cp.cpm.finish_date, cp.mc?.finish_p80_date);
  return (
    <ul className="cp-verdict">
      <li><span className="cp-k">{t("If everything arrives as planned")}</span>
        <span>{t("the project finishes on")} <b>{niceDate(cp.cpm.finish_date, locale)}</b>.</span></li>
      {cp.mc?.finish_p80_date && <li><span className="cp-k">{t("Allowing for realistic delays")}</span>
        <span>{t("it finishes by")} <b>{niceDate(cp.mc.finish_p80_date, locale)}</b>{slip && slip > 0 ? <> — <b>{slip} {t("days later")}</b></> : null}
          <Tip text={t("8 out of 10 simulated outcomes finish on or before this date (the P80 finish), using each supplier's real delivery history.")} /></span></li>}
      {top && <li><span className="cp-k">{t("What is causing it")}</span>
        <span><b>{top.item}</b> {t("is the item holding up the finish: its delivery alone pushes the end date by about")} <b>{whole(top.delay_caused_days)} {t("days")}</b>.</span></li>}
    </ul>);
}

/** The critical-path panel on the equipment tracker. Renders nothing when no item has a lead-time estimate. */
export function CriticalPathPanel({ projectId, tick }: { projectId: string; tick: number }) {
  const { t, locale } = useApp();
  const [cp, err] = useLoad(() => api<CriticalPath>(`/projects/${projectId}/critical-path`), [projectId, tick]);
  if (err || !cp || !cp.cpm.nodes.length) return null;
  const critical = new Set(cp.cpm.critical_path);
  const delay = Object.fromEntries(cp.ranking.map((r) => [r.item, r.delay_caused_days]));
  const rows: Row[] = cp.cpm.nodes.map((n) => ({ n, critical: critical.has(n.code), delay: Number(delay[n.code] || 0),
    lateBy: n.planned_arrival > n.late_start + LATE_SLACK ? n.planned_arrival - n.late_start : 0 }))
    .sort((a, b) => b.delay - a.delay || a.n.total_float - b.n.total_float);
  const max = Math.max(1, ...rows.map((r) => Math.max(r.n.planned_arrival, r.n.late_start))) * 1.05;
  const top = cp.ranking.filter((r) => r.delay_caused_days > 0)[0];
  return (
    <section className="x-card" id="critical-path" aria-labelledby="cp-h">
      <header className="x-card-h"><h2 id="cp-h">{t("Critical path: will the project finish on time?")}</h2>
        <Tip text={t("The critical path is the chain of items with no spare time. If any of them arrives late, the whole project finishes late.")} /></header>
      <Verdict cp={cp} top={top} />
      <div className="tablewrap" tabIndex={0}><table className="x-table cp-table">
        <thead><tr><th>{t("Item")}</th><th>{t("Must be on site by")}</th><th>{t("Planned arrival")}</th><th>{t("Spare time")}</th>
          <th className="num">{t("Delay it causes")}</th><th className="cp-col">{t("Timeline")} <span className="cp-key"><i className="due" />{t("deadline")} <i className="arr" />{t("arrival")}</span></th></tr></thead>
        <tbody>{rows.map((r) => (
          <tr key={r.n.code} className={r.critical ? "cp-crit" : ""}>
            <td><b>{r.n.code}</b> {r.critical && <Badge tone="neutral">{t("Critical")}</Badge>}</td>
            <td className="nowrap">{niceDate(r.n.latest_arrival_date || addDays(cp.start_date, r.n.late_start), locale)}</td>
            <td className="nowrap">{niceDate(addDays(cp.start_date, r.n.planned_arrival), locale)}</td>
            <td><Margin r={r} /></td>
            <td className="num">{r.delay > 0 ? <b>+{whole(r.delay)} {t("days")}</b> : <span className="muted">{t("None")}</span>}</td>
            <td className="cp-col"><MiniBar r={r} max={max} /></td>
          </tr>))}</tbody>
      </table></div>
      {(cp.excluded || []).length > 0 && <p className="x-foot-note">{t("Not included yet (no delivery estimate)")}: {(cp.excluded || []).map((e) => e.code).join(", ")}</p>}
    </section>);
}
