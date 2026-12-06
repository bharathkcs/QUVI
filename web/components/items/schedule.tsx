"use client";
/** Schedule & risk: the arrival window against the date needed, the manufacturing-time range, what would help, and why
 *  the item may be late (each cause sized by the days it adds). */
import { FormEvent, useState } from "react";
import { api, errorText, pct } from "@/lib/api";
import { useApp } from "@/lib/app";
import type { ItemDetail, RiskResult, WhatIfResult } from "@/lib/models";
import { humanize, methodLabel, niceDate, plain, spanWords } from "@/lib/humanize";
import { Icon, IconName } from "../icons";
import { Empty, Panel, Tip } from "../ui";
import { daysBetween, riskTone } from "./model";

const DAY = 864e5;
const ms = (s: string) => new Date(s).getTime();

/** The arrival window against the date needed on one timeline. */
export function ArrivalWindow({ r }: { r: RiskResult }) {
  const { t } = useApp();
  const lo = Math.min(ms(r.arrival.p10), ms(r.required_on_site)) - DAY * 25, hi = Math.max(ms(r.arrival.p90), ms(r.required_on_site)) + DAY * 25;
  const x = (s: string) => ((ms(s) - lo) / (hi - lo)) * 100;
  const lateBy = daysBetween(r.required_on_site, r.arrival.p50);
  const tone = riskTone(r.p_late);
  return (
    <section className={`card it-window ${tone}`} aria-label={t("Arrival window")}>
      <div className="it-window-head">
        <h3>{lateBy > 3 ? `${t("Most likely")} ${spanWords(lateBy)} ${t("after the date needed")}` : lateBy < -3
          ? `${t("Most likely")} ${spanWords(lateBy)} ${t("before the date needed")}` : t("Most likely on time")}</h3>
        <span className={`chip ${tone}`}>{pct(r.p_late)} {t("chance late")}</span></div>
      <div className="it-tl" aria-hidden="true">
        <div className="it-tl-range" style={{ left: `${x(r.arrival.p10)}%`, width: `${x(r.arrival.p90) - x(r.arrival.p10)}%` }} />
        <div className="it-tl-mark p50" style={{ left: `${x(r.arrival.p50)}%` }}><span>{t("Most likely")}<b>{niceDate(r.arrival.p50)}</b></span></div>
        <div className="it-tl-mark ros" style={{ left: `${x(r.required_on_site)}%` }}><span>{t("Needed on site")}<b>{niceDate(r.required_on_site)}</b></span></div>
      </div>
      <p className="small muted u-m0">{t("Likely arrival window")}: <b>{niceDate(r.arrival.p10)}</b> {t("to")} <b>{niceDate(r.arrival.p90)}</b>
        <Tip text={t("From 10,000 simulated deliveries that combine manufacturing time, shipping and open alerts.")} /></p>
    </section>);
}

export function WhatIf({ id, r }: { id: string; r: RiskResult }) {
  const { t, toast } = useApp();
  const [sel, setSel] = useState<string[]>([]);
  const [out, setOut] = useState<{ n: number; r: WhatIfResult } | null>(null);
  const toggle = async (a: string, on: boolean) => {
    const next = on ? [...sel, a] : sel.filter((s) => s !== a); setSel(next);
    if (!next.length) { setOut(null); return; }
    try { setOut({ n: next.length, r: (await api<{ result: WhatIfResult }>(`/items/${id}/risk/what-if`, { method: "POST", body: { actions: next } })).result }); }
    catch (e) { toast(errorText(e), "bad"); }
  };
  return (
    <Panel icon="zap" tone="ok" title={t("What you can do")} sub={t("Tick actions to see how much they would help. Nothing changes until you act on it.")}>
      {r.actions.length ? <div className="options">{r.actions.map((a) => (
        <label key={a.action} className={`option it-option ${sel.includes(a.action) ? "on" : ""}`}>
          <input type="checkbox" data-wi={a.action} checked={sel.includes(a.action)} onChange={(e) => toggle(a.action, e.target.checked)} />
          <span className="grow"><b>{a.label}</b>
            <span className="small muted">{t("Late chance")} {pct(r.p_late)} → {pct(a.p_late_after)}</span></span>
          <span className="it-save"><b>−{a.days_saved_p50}</b><small>{t("days")}</small></span>
        </label>))}</div> : <p className="muted">{t("No actions found that would move the arrival date.")}</p>}
      <div id="wi-out" className={out ? "result-box" : ""} aria-live="polite">{out && <><Icon name="target" size={16} />
        <span>{t("With")} {out.n} {t(out.n === 1 ? "action" : "actions")}: {t("late chance")} <b>{pct(r.p_late)} → {pct(out.r.p_late)}</b>{", "}
          {t("most likely arrival")} <b>{niceDate(out.r.arrival.p50)}</b>.</span></>}</div>
    </Panel>);
}

interface RiskDriver { text: string; component?: string; delta_expected_delay_days?: number; median_days?: number }
const DRIVER_ICON: Record<string, IconName> = { fabrication: "factory", submittal: "file", transport: "truck", disruption: "alert", customs: "shield" };

/** Why it may be late: each cause with a bar sized by the expected days of delay it adds. */
export function WhyLate({ r }: { r: RiskResult }) {
  const { t } = useApp();
  const ds = r.drivers as RiskDriver[];
  const max = Math.max(0.1, ...ds.map((d) => d.delta_expected_delay_days ?? 0));
  return (
    <Panel icon="help" tone="warn" title={t("Why it may be late")} sub={t("Each cause, sized by how many days of delay it adds on average")}>
      {r.narrative && <p className="lead it-narr">{plain(r.narrative)}</p>}
      <ul className="it-drivers">{ds.map((d) => (
        <li key={d.text}><span className="ptile warn"><Icon name={DRIVER_ICON[d.component || ""] || "arrowRight"} size={15} /></span>
          <span className="grow u-min0"><b>{plain(d.text).replace(/\s*\(A\d\)/, "")}</b>
            {d.delta_expected_delay_days != null && <span className="it-bar"><span style={{ width: `${Math.max(3, (d.delta_expected_delay_days / max) * 100)}%` }} /></span>}</span>
          {d.delta_expected_delay_days != null && <span className="it-days">+{Math.round(d.delta_expected_delay_days * 10) / 10} <small>{t("days")}</small></span>}
        </li>))}</ul>
    </Panel>);
}

/** Manufacturing time as a range bar (earliest to latest likely), with the supplier's quote marked on it. */
export function Manufacturing({ it }: { it: ItemDetail }) {
  const { t } = useApp();
  const lt = it.lead_time?.result;
  if (!lt?.weeks) return <Panel icon="factory" tone="info" title={t("Manufacturing time")}>
    <Empty icon="clock" tone="grey" title={it.lead_time?.summary || t("No estimate yet.")} /></Panel>;
  const { p10, p50, p90 } = lt.weeks, q = lt.vendor_quote_weeks ?? null;
  const lo = Math.min(p10, q ?? p10) * 0.85, hi = Math.max(p90, q ?? p90) * 1.08;
  const x = (w: number) => ((w - lo) / (hi - lo)) * 100;
  return (
    <Panel icon="factory" tone="info" title={t("Manufacturing time")} tip={t("How long the supplier needs to make the item after drawings are approved.")}>
      <div className="big-range"><b>{Math.round(p10)}–{Math.round(p90)}</b> <span>{t("weeks")}</span><span className="muted"> · {t("most likely")} {Math.round(p50)}</span></div>
      <div className="it-range" aria-hidden="true">
        <span className="it-range-band" style={{ left: `${x(p10)}%`, width: `${x(p90) - x(p10)}%` }} />
        <span className="it-range-p50" style={{ left: `${x(p50)}%` }} />
        {q != null && <span className="it-range-q" style={{ left: `${x(q)}%` }}><small>{t("Quoted")} {q}w</small></span>}
      </div>
      <dl className="kv it-kv">
        <dt>{t("Supplier quoted")}</dt><dd>{q != null ? `${q} ${t("weeks")}` : <span className="na">{t("Not quoted")}</span>}</dd>
        <dt>{t("Counted from")}</dt><dd>{niceDate(lt.release_date)} <span className="muted small">({humanize(lt.release_date_basis)})</span></dd>
        <dt>{t("Worked out using")}</dt><dd>{t(methodLabel(lt.method))}</dd></dl>
      <ul className="reasons">{lt.drivers.map((d) => <li key={d.text}><Icon name="arrowRight" size={13} />{plain(d.text)}</li>)}</ul>
    </Panel>);
}

export function RequiredDateForm({ id, reload }: { id: string; reload: () => void }) {
  const { t, toast } = useApp();
  const save = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault(); const f = new FormData(e.currentTarget);
    try { await api(`/items/${id}`, { method: "PATCH", body: { required_on_site: f.get("d"), total_float_days: f.get("f") ? +String(f.get("f")) : null } }); reload(); }
    catch (er) { toast(errorText(er), "bad"); }
  };
  return (
    <form className="card it-ros" id="ros" onSubmit={save}>
      <span className="ptile warn lg"><Icon name="calendar" size={20} /></span>
      <div className="grow"><b>{t("When do you need this on site?")}</b><p className="small muted u-m0">{t("Add the date and the app works out the chance it arrives late.")}</p></div>
      <div className="row"><input className="u-w-auto" type="date" name="d" required aria-label="Required on site" />
        <input className="u-w-200" type="number" name="f" placeholder={t("Schedule float (days)")} aria-label="Total float (days)" /><button>{t("Save")}</button></div></form>);
}

export function ScheduleTab({ it, rk }: { it: ItemDetail; rk: RiskResult | null }) {
  const { t, feature } = useApp();
  return (
    <div className="stack">
      {rk ? <ArrivalWindow r={rk} /> : <div className="card"><Empty icon="info" tone="grey" title={t("No delivery estimate yet.")}
        hint={it.risk?.summary || t("An estimate appears once the item has a manufacturing-time range and a date needed on site.")} /></div>}
      <div className="grid g2 u-align-start">
        <div className="stack">{rk && <WhyLate r={rk} />}{rk && feature("what_if") && <WhatIf id={it.id} r={rk} />}</div>
        <Manufacturing it={it} />
      </div>
    </div>);
}
