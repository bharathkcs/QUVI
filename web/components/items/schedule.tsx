"use client";
/** Schedule & risk: when it will arrive against the date needed, the manufacturing time as a small chart, what would
 *  help, and why the item may be late (each cause sized by the days it adds). Redesigned for clarity (owner review). */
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

/** When it will arrive, in three steps a reader takes in at a glance: the date needed, how late or early, and the most
 *  likely arrival (with its window). Below, one line where green is "in time", red is "late", the shaded band is the
 *  likely arrival window and the dot the most likely day. */
export function ArrivalWindow({ r }: { r: RiskResult }) {
  const { t } = useApp();
  const lo = Math.min(ms(r.arrival.p10), ms(r.required_on_site)) - DAY * 20, hi = Math.max(ms(r.arrival.p90), ms(r.required_on_site)) + DAY * 20;
  const x = (s: string) => ((ms(s) - lo) / (hi - lo)) * 100;
  const gap = daysBetween(r.required_on_site, r.arrival.p50);
  const tone = riskTone(r.p_late);
  const verdict = Math.abs(gap) <= 3 ? t("On time") : spanWords(gap);
  return (
    <section className={`card aw ${tone}`} aria-label={t("When it will arrive")}>
      <header className="aw-head"><h3>{t("When it will arrive")}</h3><span className={`chip ${tone}`}>{pct(r.p_late)} {t("chance late")}</span></header>
      <div className="aw-cmp">
        <div className="aw-box need"><span><Icon name="flag" size={13} />{t("Needed on site")}</span><b>{niceDate(r.required_on_site)}</b></div>
        <div className={`aw-gap ${tone}`}><Icon name="arrowRight" size={16} /><b>{verdict}</b>{Math.abs(gap) > 3 && <span>{t(gap > 0 ? "late" : "early")}</span>}</div>
        <div className={`aw-box most ${tone}`}><span><Icon name="truck" size={13} />{t("Most likely arrival")}</span><b>{niceDate(r.arrival.p50)}</b>
          <small>{t("could be")} {niceDate(r.arrival.p10)} – {niceDate(r.arrival.p90)}</small></div>
      </div>
      <div className="aw-line" aria-hidden="true">
        <span className="aw-ok" style={{ width: `${x(r.required_on_site)}%` }} />
        <span className="aw-late" style={{ left: `${x(r.required_on_site)}%` }} />
        <span className="aw-win" style={{ left: `${x(r.arrival.p10)}%`, width: `${x(r.arrival.p90) - x(r.arrival.p10)}%` }} />
        <span className="aw-need" style={{ left: `${x(r.required_on_site)}%` }} />
        <span className="aw-dot" style={{ left: `${x(r.arrival.p50)}%` }} />
      </div>
      <ul className="aw-legend">
        <li className="ok">{t("Arrives in time")}</li><li className="late">{t("Arrives late")}</li>
        <li className="win">{t("Likely arrival window")}</li><li className="dot">{t("Most likely day")}</li><li className="need">{t("Date needed")}</li>
        <li className="aw-src"><Tip text={t("From 10,000 simulated deliveries that combine manufacturing time, shipping and open alerts.")} /></li>
      </ul>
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
    <Panel icon="help" tone="warn" title={t("Why it may be late")} sub={t("Each cause, sized by how many days of delay it adds on average")} flush>
      {r.narrative && <p className="it-narr">{plain(r.narrative)}</p>}
      <table className="x-table it-drv-t">
        <thead><tr><th>{t("Cause")}</th><th className="u-w-220">{t("Days of delay it adds")}</th></tr></thead>
        <tbody>{ds.map((d) => (
          <tr key={d.text}><td><span className="pk2-who"><span className="ptile warn"><Icon name={DRIVER_ICON[d.component || ""] || "arrowRight"} size={14} /></span>
            <span>{plain(d.text).replace(/\s*\(A\d\)/, "")}</span></span></td>
            <td>{d.delta_expected_delay_days != null ? <span className="it-drv"><span className="it-bar"><span style={{ width: `${Math.max(3, (d.delta_expected_delay_days / max) * 100)}%` }} /></span>
              <b>+{Math.round(d.delta_expected_delay_days * 10) / 10}</b></span> : <span className="na">{t("Not sized")}</span>}</td></tr>))}</tbody>
      </table>
    </Panel>);
}

interface MfgFacts { q: number | null; p10: number; p50: number; p90: number; today: number | null; deadline: number | null }

/** Weeks since the order release for today and for the latest date the item can leave the factory (the date needed
 *  minus the shipping time, taken from the delivery estimate when there is one, else 30 days). */
function mfgFacts(it: ItemDetail, rk: RiskResult | null): MfgFacts | null {
  const lt = it.lead_time?.result;
  if (!lt?.weeks) return null;
  const { p10, p50, p90 } = lt.weeks;
  const rel = lt.release_date ? ms(lt.release_date) : NaN;
  const ok = Number.isFinite(rel);
  const made = ok ? rel + p50 * 7 * DAY : NaN;
  const ship = rk && ok ? Math.max(0, (ms(rk.arrival.p50) - made) / DAY) : 30;
  const ros = it.required_on_site ? ms(it.required_on_site) : NaN;
  return { q: lt.vendor_quote_weeks ?? null, p10, p50, p90,
    today: ok ? (Date.now() - rel) / (7 * DAY) : null,
    deadline: ok && Number.isFinite(ros) ? (ros - ship * DAY - rel) / (7 * DAY) : null };
}

const wk = (w: number) => Math.round(w);

/** Three plain sentences: the quote against the market, the room left before it must ship, and how far along it is. */
function mfgSentences(f: MfgFacts, t: (k: string) => string): { icon: IconName; hue: string; text: string }[] {
  const out: { icon: IconName; hue: string; text: string }[] = [];
  if (f.q == null) out.push({ icon: "help", hue: "sky", text: t("The supplier has not quoted a manufacturing time yet, so only the typical range is shown.") });
  else {
    const d = wk(f.q - f.p50);
    out.push(f.q < f.p10 ? { icon: "alert", hue: "amber", text: `${t("The quote of")} ${f.q} ${t("weeks is faster than almost every similar item. Ask the supplier how they will hit it.")}` }
      : Math.abs(d) <= 1 ? { icon: "checkCircle", hue: "green", text: `${t("The quote of")} ${f.q} ${t("weeks is in line with similar items.")}` }
      : { icon: d < 0 ? "trend" : "clock", hue: d < 0 ? "sky" : "amber", text: `${t("The quote of")} ${f.q} ${t("weeks is")} ${Math.abs(d)} ${t(d < 0 ? "weeks shorter than usual." : "weeks longer than usual.")}` });
  }
  if (f.deadline == null) out.push({ icon: "calendar", hue: "rose", text: t("Add the date needed on site to see how much room there is.") });
  else {
    const room = wk(f.deadline - f.p90);
    out.push(room >= 0 ? { icon: "checkCircle", hue: "green", text: `${t("Even a slow build leaves")} ${room} ${t(room === 1 ? "week" : "weeks")} ${t("before it must leave the factory.")}` }
      : f.deadline >= f.p50 ? { icon: "alert", hue: "amber", text: `${t("A typical build makes it, but a slow one would be")} ${-room} ${t(-room === 1 ? "week" : "weeks")} ${t("too late.")}` }
      : { icon: "xCircle", hue: "rose", text: `${t("It must leave the factory by week")} ${wk(f.deadline)}${t(", before a typical build is done.")}` });
  }
  if (f.today != null) {
    const left = wk(f.p50 - f.today);
    out.push(f.today < 0 ? { icon: "file", hue: "iris", text: `${t("The build starts in")} ${-wk(f.today)} ${t("weeks, once drawings are approved.")}` }
      : left > 0 ? { icon: "factory", hue: "violet", text: `${t("Week")} ${wk(f.today)} ${t("of the build. About")} ${left} ${t(left === 1 ? "week" : "weeks")} ${t("to go on a typical build.")}` }
      : { icon: "box", hue: "teal", text: t("A typical build would be finished by now. Confirm the dispatch date with the supplier.") });
  }
  return out;
}

const TICK_WEEKS = [5, 10, 20, 25, 50];

/** Axis ticks every 5, 10, 20, 25 or 50 weeks, so there are about five. */
function ticks(max: number): number[] {
  const step = TICK_WEEKS.find((s) => max / s <= 6) ?? 100;
  return Array.from({ length: Math.floor(max / step) + 1 }, (_, i) => i * step);
}

interface Bar { key: string; label: string; from: number; to: number; mid?: number; value: string; cls: string }

/** The build as a small chart, every bar counted in weeks from the order release: the supplier's quote and the typical
 *  range for similar items, with "Must leave the factory" and "Today" as labelled lines across both. */
function BuildChart({ f }: { f: MfgFacts }) {
  const { t } = useApp();
  const max = Math.max(f.p90, f.q ?? 0, f.deadline ?? 0, f.today ?? 0, 1) * 1.08;
  const x = (w: number) => `${Math.max(0, Math.min(100, (w / max) * 100))}%`;
  const bars: Bar[] = [
    ...(f.q != null ? [{ key: "q", label: t("Supplier's quote"), from: 0, to: f.q, value: `${f.q} ${t("weeks")}`, cls: "q" }] : []),
    { key: "typ", label: t("Typical build"), from: f.p10, to: f.p90, mid: f.p50, value: `${wk(f.p10)}–${wk(f.p90)} ${t("weeks")}`, cls: "typ" },
  ];
  const late = f.deadline != null && f.deadline < f.p90;
  return (
    <div className="mf2" role="img" aria-label={`${bars.map((b) => `${b.label} ${b.value}`).join(", ")}${f.deadline != null ? `, ${t("must leave the factory by week")} ${wk(f.deadline)}` : ""}`}>
      <div className="mf2-row mf2-top"><span />
        <div className="mf2-plot">{f.deadline != null && <span className={`mf2-tag dl ${late ? "bad" : "ok"}`} style={{ left: x(f.deadline) }}>{t("Must leave factory")} · {t("week")} {wk(f.deadline)}</span>}</div></div>
      {bars.map((b) => (
        <div key={b.key} className="mf2-row"><span className="mf2-lab">{b.label}<b>{b.value}</b></span>
          <div className="mf2-plot"><span className={`mf2-bar ${b.cls}`} style={{ left: x(b.from), width: `calc(${x(b.to)} - ${x(b.from)})` }} />
            {b.mid != null && <span className="mf2-mid" style={{ left: x(b.mid) }} title={`${t("usually")} ${wk(b.mid)} ${t("weeks")}`} />}</div></div>))}
      <div className="mf2-row mf2-axis"><span className="mf2-lab muted">{t("Weeks after the order")}</span>
        <div className="mf2-plot">{ticks(max).map((w) => <span key={w} style={{ left: x(w) }}>{w}</span>)}
          {f.today != null && f.today >= 0 && <span className="mf2-tag now" style={{ left: x(f.today) }}>{t("Today")} · {t("week")} {wk(f.today)}</span>}</div></div>
      <div className="mf2-lines" aria-hidden="true">
        {late && f.deadline != null && <span className="mf2-zone" style={{ left: x(f.deadline) }} />}
        {f.deadline != null && <span className={`mf2-vline dl ${late ? "bad" : "ok"}`} style={{ left: x(f.deadline) }} />}
        {f.today != null && f.today >= 0 && <span className="mf2-vline now" style={{ left: x(f.today) }} />}
      </div>
    </div>);
}

/** Manufacturing time: three numbers, a small chart of the quote against the typical build with the deadline to leave
 *  the factory and today, then three plain sentences. */
export function Manufacturing({ it, rk = null }: { it: ItemDetail; rk?: RiskResult | null }) {
  const { t } = useApp();
  const lt = it.lead_time?.result, f = mfgFacts(it, rk);
  if (!lt || !f) return <Panel icon="factory" tone="info" title={t("Manufacturing time")}>
    <Empty icon="clock" tone="grey" title={it.lead_time?.summary || t("No estimate yet.")} /></Panel>;
  const left = f.deadline != null && f.today != null ? Math.max(0, wk(f.deadline - Math.max(0, f.today))) : null;
  return (
    <Panel icon="factory" tone="info" title={t("Manufacturing time")} tip={t("How long the supplier needs to make the item after drawings are approved.")}>
      <div className="mf">
        <div className="mf-stats">
          <div className="mf-stat hue-amber"><span>{t("Supplier's quote")}</span><b>{f.q != null ? `${f.q}` : "—"}<small>{t("weeks")}</small></b></div>
          <div className="mf-stat hue-iris"><span>{t("Typical build")}</span><b>{wk(f.p10)}–{wk(f.p90)}<small>{t("weeks")}</small></b></div>
          <div className={`mf-stat ${f.deadline == null ? "hue-sky" : f.deadline >= f.p90 ? "hue-green" : f.deadline >= f.p50 ? "hue-amber" : "hue-rose"}`}>
            <span>{t("Weeks left to build")}</span><b>{left ?? "—"}<small>{t("weeks")}</small></b></div>
        </div>
        <BuildChart f={f} />
        <ul className="mf-facts">{mfgSentences(f, t).map((x) => <li key={x.text} className={`hue-${x.hue}`}><span className="mf-ic"><Icon name={x.icon} size={15} /></span><span>{x.text}</span></li>)}</ul>
        <p className="small muted u-m0">{t("Counted from the order release on")} {niceDate(lt.release_date)} ({humanize(lt.release_date_basis).toLowerCase()}) · {t("worked out using")} {t(methodLabel(lt.method)).toLowerCase()}</p>
        {lt.drivers.length > 0 && <details className="mf-why"><summary><Icon name="help" size={14} />{t("What shapes this range")}</summary>
          <ul className="reasons">{lt.drivers.map((d) => <li key={d.text}><Icon name="arrowRight" size={13} />{plain(d.text)}</li>)}</ul></details>}
      </div>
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
    <div className="it-sched">
      {rk ? <ArrivalWindow r={rk} /> : <div className="card"><Empty icon="info" tone="grey" title={t("No delivery estimate yet.")}
        hint={it.risk?.summary || t("An estimate appears once the item has a manufacturing-time range and a date needed on site.")} /></div>}
      <div className="it-sched-2">{rk && <WhyLate r={rk} />}<Manufacturing it={it} rk={rk} /></div>
      {rk && feature("what_if") && <WhatIf id={it.id} r={rk} />}
    </div>);
}
