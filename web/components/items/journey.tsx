"use client";
/** The item's journey, like a parcel tracker: the stages from order to site with their most likely dates, then two even
 *  cards: every stage with its date and state, and the route stop by stop (with any alert on a stop). The current stage
 *  pulses and the line into the next stage fills to how far along it is; all motion stops under reduced motion. */
import Link from "next/link";
import { useApp } from "@/lib/app";
import { niceDate } from "@/lib/humanize";
import { Icon, IconName } from "../icons";
import { currentStage, legMode, Mode, MODE_ICON, MODE_LABEL, routeProgress, Stage, Stop } from "./model";

const fmt = (d: Date | null, locale: string) => (d ? niceDate(d.toISOString(), locale) : null);

/** How far the item is from the current stage to the next one, 0..1 (0 when either date is unknown). */
function legShare(stages: Stage[], cur: number, now = Date.now()): number {
  const a = stages[cur]?.date, b = stages[cur + 1]?.date;
  if (!a || !b || b <= a) return 0;
  return Math.max(0, Math.min(1, (now - a.getTime()) / (b.getTime() - a.getTime())));
}

export function StageStepper({ stages, cur }: { stages: Stage[]; cur: number }) {
  const { t, locale } = useApp();
  const leg = legShare(stages, cur);
  return (
    <ol className="jr-steps" aria-label={t("Delivery stages")} tabIndex={0}>
      {stages.map((s, i) => {
        const state = i < cur ? "done" : i === cur ? "now" : "next";
        const isLeg = i === cur + 1 && cur >= 0;
        return (
          <li key={s.key} className={`jr-step ${state} ${isLeg ? "leg" : ""}`} aria-current={state === "now" ? "step" : undefined}
            style={{ ["--i" as string]: i, ...(isLeg ? { ["--leg" as string]: leg } : {}) }}>
            <span className="jr-dot"><Icon name={state === "done" ? "check" : s.icon} size={state === "now" ? 17 : 15} /></span>
            <span className="jr-lbl"><b>{t(s.label)}</b>
              <span className="small">{fmt(s.date, locale) ?? t("Date not known yet")}</span>
              {state === "now" && <span className="jr-now"><i aria-hidden="true" />{t("Most likely here today")}</span>}
              {isLeg && leg > 0 && <span className="jr-legpct">{Math.round(leg * 100)}% {t("of the way here")}</span>}</span>
          </li>);
      })}
    </ol>);
}

const STOP_ICON: Record<Stop["kind"], IconName> = { origin: "factory", port: "ship", waypoint: "pin", site: "building" };

function StageTable({ stages, cur }: { stages: Stage[]; cur: number }) {
  const { t, locale } = useApp();
  return (
    <section className="x-card jr-card" aria-labelledby="jr-stages-h">
      <h3 id="jr-stages-h">{t("Stage dates")}</h3>
      <table className="x-table">
        <thead><tr><th>{t("Stage")}</th><th>{t("Most likely date")}</th><th>{t("Status")}</th></tr></thead>
        <tbody>{stages.map((s, i) => { const st = i < cur ? "done" : i === cur ? "now" : "next"; return (
          <tr key={s.key} className={`jr-row ${st} ${st === "now" ? "jr-now-row" : ""}`}>
            <td><span className="pk2-who"><span className={`jr-ic ${st}`}><Icon name={st === "done" ? "check" : s.icon} size={13} /></span>
              <span className="u-min0"><b>{t(s.label)}</b><span className="pk2-sub">{t(s.hint)}</span></span></span></td>
            <td className="nowrap">{fmt(s.date, locale) ?? <span className="na">{t("Not known yet")}</span>}</td>
            <td>{st === "done" ? <span className="chip nodot ok">{t("Done")}</span> : st === "now" ? <span className="chip nodot info">{t("Most likely here today")}</span>
              : <span className="chip nodot grey">{t("Coming up")}</span>}</td></tr>); })}</tbody>
      </table>
    </section>);
}

/** The stop the item is most likely at or heading to: the factory before dispatch, the site once delivered, and in
 *  between the stop ahead on the route, from how far through transit it is. */
function hereIndex(stops: Stop[], stages: Stage[], cur: number): number {
  const key = stages[cur]?.key;
  if (!stops.length || cur < 0) return -1;
  if (key === "delivered") return stops.length - 1;
  if (key === "transit" || key === "customs") return Math.min(stops.length - 1, Math.max(1, Math.ceil(routeProgress(stages) * (stops.length - 1))));
  return 0;
}

function RouteList({ stops, mode, here, hereLabel }: { stops: Stop[]; mode: Mode; here: number; hereLabel: string }) {
  const { t } = useApp();
  return (
    <section className="x-card jr-card" aria-labelledby="jr-route-h">
      <h3 id="jr-route-h">{t("Route")}</h3>
      {stops.length > 1 ? <ol className="jr-route">{stops.map((s, i) => { const next = stops[i + 1]; const m = next ? legMode(s, next, mode) : null; return (
        <li key={`${s.name}-${i}`} className={`${s.alert ? (s.alert.severity >= 8 ? "bad" : "warn") : ""} ${i < here ? "past" : ""} ${i === here ? "here" : ""}`}
          aria-current={i === here ? "location" : undefined}>
          <span className="jr-ic"><Icon name={s.alert ? "alert" : STOP_ICON[s.kind]} size={14} /></span>
          <span className="u-min0 grow"><b>{s.name}{i === here && <span className="jr-here"><i aria-hidden="true" />{t(hereLabel)}</span>}</b><span className="pk2-sub">{t(s.kind === "origin" ? "Supplier's factory" : s.kind === "site" ? "Your site" : s.kind === "port" ? "Port" : "Stop on the way")}
            {m ? ` · ${t("then")} ${t(MODE_LABEL[m]).toLowerCase()}` : ""}</span>
            {s.alert && <span className="jr-alert">{t("Alert")} · {t("severity")} {s.alert.severity}: {String(s.alert.message).replace(/^Severity \d+:\s*/, "")}</span>}</span>
        </li>); })}</ol>
        : <p className="na"><Icon name="pin" size={14} /> {t("The delivery route appears here once the supplier's origin is known.")}</p>}
      {stops.some((s) => s.alert) && <p className="small jr-alertnote"><Icon name="alert" size={14} /> {t("A disruption is reported on this route.")} <Link href="/alerts/">{t("See alerts")}</Link></p>}
    </section>);
}

interface JourneyProps { stops: Stop[]; stages: Stage[]; mode: Mode }

export function Journey({ stops, stages, mode }: JourneyProps) {
  const { t, locale } = useApp();
  const cur = currentStage(stages);
  const next = stages[cur + 1];
  const where = cur < 0 ? t("Not ordered yet") : t(stages[cur].label);
  return (
    <div className="jr" id="journey">
      <section className="x-card jr-top">
        <div className="jr-head">
          <span className={`jr-mode mode-${mode}`}><Icon name={MODE_ICON[mode]} size={20} /></span>
          <div className="grow u-min0"><div className="jr-kicker">{t(MODE_LABEL[mode])} · {stops.length ? `${stops[0].name} → ${stops[stops.length - 1].name}` : t("Route not known yet")}</div>
            <h3 className="jr-title">{where}</h3></div>
          {next && <div className="jr-next"><span>{t("Next")}</span><b>{t(next.label)}</b><small>{next.date ? fmt(next.date, locale) : t("Date not known yet")}</small></div>}
        </div>
        <StageStepper stages={stages} cur={cur} />
      </section>
      <div className="jr-grid"><StageTable stages={stages} cur={cur} /><RouteList stops={stops} mode={mode} here={hereIndex(stops, stages, cur)}
        hereLabel={stages[cur]?.key === "delivered" ? "Arrived" : stages[cur]?.key === "transit" || stages[cur]?.key === "customs" ? "Heading here" : "At the factory"} /></div>
    </div>);
}

/** A compact progress track for lists: the mode icon at the item's position from order to site. */
export function MiniTrack({ progress, mode, tone, label }: { progress: number | null; mode: Mode; tone: string; label: string }) {
  const p = progress ?? 0;
  return (
    <span className={`mt ${tone} ${progress == null ? "unknown" : ""}`} role="img" aria-label={label}>
      <span className="mt-track"><span className="mt-fill" style={{ width: `${Math.max(3, p * 100)}%` }} /></span>
      <span className="mt-veh" style={{ left: `${p * 100}%` }}><Icon name={MODE_ICON[mode]} size={13} /></span>
      <span className="mt-end"><Icon name="pin" size={11} /></span>
    </span>);
}
