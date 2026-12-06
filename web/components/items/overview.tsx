"use client";
/** Overview: the answer first (chance of arriving late, needed vs most likely arrival), then the key facts as tiles, the
 *  top causes and the actions that would help, and where the item is on its journey. */
import { ReactNode } from "react";
import { pct } from "@/lib/api";
import { useApp } from "@/lib/app";
import type { RiskResult } from "@/lib/models";
import { niceDate, plain, spanWords, submittalState } from "@/lib/humanize";
import { Icon, IconName } from "../icons";
import { StageStepper } from "./journey";
import { currentStage, daysBetween, ItemFull, Mode, MODE_ICON, MODE_LABEL, riskTone, Stage, Stop } from "./model";

/** A half-circle gauge for the chance of arriving late. */
export function Gauge({ p }: { p: number | null }) {
  const { t } = useApp();
  const tone = riskTone(p);
  const v = p ?? 0;
  return (
    <div className={`it-gauge ${tone}`} role="img" aria-label={p == null ? t("No estimate yet") : `${pct(v)} ${t("chance of arriving late")}`}>
      <svg viewBox="0 0 120 70" aria-hidden="true">
        <path className="g-trk" d="M10 62 A50 50 0 0 1 110 62" pathLength={100} />
        <path className="g-val" d="M10 62 A50 50 0 0 1 110 62" pathLength={100} strokeDasharray={`${Math.max(1, v * 100)} 100`} />
      </svg>
      <div className="it-gauge-c"><b>{p == null ? "?" : pct(v)}</b><span>{t(p == null ? "no estimate yet" : "chance late")}</span></div>
    </div>);
}

function DateVs({ it, rk }: { it: ItemFull; rk: RiskResult | null }) {
  const { t } = useApp();
  const gap = rk ? daysBetween(rk.required_on_site, rk.arrival.p50) : null;
  const tone = riskTone(rk?.p_late);
  return (
    <div className="it-vs">
      <div className="it-vs-box"><span><Icon name="flag" size={13} />{t("Needed on site")}</span>
        <b>{it.required_on_site ? niceDate(it.required_on_site) : t("Date missing")}</b></div>
      <div className={`it-vs-gap ${tone}`}>{gap == null ? <span>{t("No estimate")}</span>
        : <><Icon name="arrowRight" size={14} /><span>{Math.abs(gap) <= 3 ? t("On time") : `${spanWords(gap)} ${t(gap > 0 ? "late" : "early")}`}</span></>}</div>
      <div className={`it-vs-box ${tone}`}><span><Icon name="truck" size={13} />{t("Most likely arrival")}</span>
        <b>{rk ? niceDate(rk.arrival.p50) : t("Not estimated yet")}</b></div>
    </div>);
}

function Headline({ rk }: { rk: RiskResult | null }) {
  const { t } = useApp();
  if (!rk) return <h2 className="it-hero-h">{t("No delivery estimate yet")}</h2>;
  const gap = daysBetween(rk.required_on_site, rk.arrival.p50);
  return <h2 className="it-hero-h">{gap > 3 ? `${t("Likely to arrive")} ${spanWords(gap)} ${t("late")}` : gap < -3
    ? `${t("Likely to arrive")} ${spanWords(gap)} ${t("early")}` : t("Likely to arrive about on time")}</h2>;
}

interface TileProps { icon: IconName; tone: string; label: string; children: ReactNode }
const Tile = ({ icon, tone, label, children }: TileProps) => (
  <div className={`hue-${tone}`}><dt><span className="it-fig-ic"><Icon name={icon} size={14} /></span>{label}</dt><dd>{children}</dd></div>);

function FactTiles({ it, mode, stops }: { it: ItemFull; mode: Mode; stops: Stop[] }) {
  const { t } = useApp();
  const lt = it.lead_time?.result, sub = submittalState(it.submittal ? it.submittal.result.overall : it.submittal_state);
  const na = (s: string) => <span className="na">{t(s)}</span>;
  return (
    <section className="x-card it-figs-card" aria-label={t("Key facts")}>
      <dl className="it-figs">
        <Tile icon="building" tone="violet" label={t("Supplier")}>{it.vendor || na("Not chosen yet")}</Tile>
        <Tile icon="box" tone="iris" label={t("Category")}>{it.category || na("Not specified")}{it.rating_class ? ` · ${it.rating_class}` : ""}</Tile>
        <Tile icon="factory" tone="sky" label={t("Manufacturing time")}>{lt?.weeks ? `${Math.round(lt.weeks.p10)}–${Math.round(lt.weeks.p90)} ${t("weeks")}` : na("Not estimated yet")}</Tile>
        <Tile icon="file" tone={sub.tone === "ok" ? "green" : sub.tone === "bad" ? "rose" : "amber"} label={t("Supplier documents")}>{t(sub.label)}</Tile>
        <Tile icon={MODE_ICON[mode]} tone="teal" label={t("Route")}>{stops.length ? `${t(MODE_LABEL[mode])} · ${stops.length} ${t("stops")}` : na("Not known yet")}</Tile>
        <Tile icon="calendar" tone="amber" label={t("Schedule float")}>{it.total_float_days != null ? `${it.total_float_days} ${t("days")}` : na("Not specified")}</Tile>
      </dl>
    </section>);
}

interface OverviewProps { it: ItemFull; rk: RiskResult | null; mode: Mode; stops: Stop[]; stages: Stage[]; go: (tab: string) => void }

function Reasons({ rk, go }: { rk: RiskResult; go: (tab: string) => void }) {
  const { t } = useApp();
  return (
    <div className="card it-mini">
      <div className="it-mini-h"><span className="ptile warn"><Icon name="help" size={15} /></span><h3>{t("Why it may be late")}</h3>
        <button type="button" className="link small" onClick={() => go("schedule")}>{t("Details")}</button></div>
      <ul className="reasons">{rk.drivers.slice(0, 3).map((d) => <li key={d.text}><Icon name="arrowRight" size={13} />{plain(d.text).replace(/\s*\(A\d\)/, "")}</li>)}</ul>
      {rk.actions.length > 0 && <>
        <div className="it-mini-h"><span className="ptile ok"><Icon name="zap" size={15} /></span><h3>{t("What you can do")}</h3>
          <button type="button" className="link small" onClick={() => go("schedule")}>{t("Try them")}</button></div>
        <ul className="it-acts">{rk.actions.map((a) => <li key={a.action}><span className="grow">{a.label}</span><span className="chip ok">−{a.days_saved_p50} {t("days")}</span></li>)}</ul></>}
    </div>);
}

export function OverviewTab({ it, rk, mode, stops, stages, go }: OverviewProps) {
  const { t } = useApp();
  const cur = currentStage(stages);
  return (
    <div className="it-over">
      <section className={`card it-hero ${riskTone(rk?.p_late)}`} aria-label={t("Delivery verdict")}>
        <Gauge p={rk ? rk.p_late : null} />
        <div className="grow u-min0"><Headline rk={rk} />
          {rk?.narrative && <p className="small muted it-hero-p">{plain(rk.narrative).split(". ").slice(0, 2).join(". ")}.</p>}
          <DateVs it={it} rk={rk} /></div>
      </section>
      <FactTiles it={it} mode={mode} stops={stops} />
      <div className="it-over-2">
        {rk ? <Reasons rk={rk} go={go} /> : <div className="card it-mini"><p className="muted u-m0">{it.risk?.summary || t("An estimate appears once the item has a manufacturing-time range and a date needed on site.")}</p></div>}
        <div className="card it-mini">
          <div className="it-mini-h"><span className="ptile teal"><Icon name={MODE_ICON[mode]} size={15} /></span><h3>{t("Where it is")}</h3>
            <button type="button" className="link small" onClick={() => go("journey")}>{t("Open the journey")}</button></div>
          <StageStepper stages={stages} cur={cur} />
        </div>
      </div>
    </div>);
}
