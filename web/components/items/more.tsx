"use client";
/** Alternatives (the current supplier against each alternative product in one comparison table, the recommended row
 *  highlighted, a row opens its spec checks inline) and History (a timeline grouped by day). */
import { Fragment, KeyboardEvent, useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp } from "@/lib/app";
import type { Alternative, AlternativesEnvelope, ItemDetail, PassportEvent, RiskResult } from "@/lib/models";
import { agentCode, assistantName, eventLabel, niceDate, plain, verdict } from "@/lib/humanize";
import { Icon, IconName } from "../icons";
import { SupplierAvatar } from "../packages/pkg-ui";
import { usePaged } from "../table";
import { Chip, Empty } from "../ui";

const DAY = 864e5;
const TRANSIT_DAYS = 30;

type RiskWord = { label: string; hue: string; icon: IconName };

/** One row of the comparison: the current supplier or an alternative product. */
interface CmpRow {
  key: string; name: string; product: string; current: boolean; alt?: Alternative;
  lead: string; arrival: number | null; match: number | null; mustHaves: boolean; risk: RiskWord;
}

const RISK_OK: RiskWord = { label: "Fits the date", hue: "green", icon: "checkCircle" };
const RISK_TIGHT: RiskWord = { label: "Tight", hue: "amber", icon: "clock" };
const RISK_LATE: RiskWord = { label: "Misses the date", hue: "rose", icon: "alert" };
const RISK_SPEC: RiskWord = { label: "Falls short of spec", hue: "rose", icon: "xCircle" };
const RISK_NA: RiskWord = { label: "Not known yet", hue: "sky", icon: "help" };

function currentRow(it: ItemDetail, rk: RiskResult | null): CmpRow {
  const w = it.lead_time?.result.weeks?.p50 ?? it.quoted_lead_time_weeks ?? null;
  const p = rk?.p_late;
  return { key: "current", name: it.vendor || "Current supplier", product: it.name, current: true, mustHaves: true, match: null,
    lead: w != null ? `${Math.round(w)} wk` : "", arrival: rk ? new Date(rk.arrival.p50).getTime() : null,
    risk: p == null ? RISK_NA : p >= 0.6 ? { ...RISK_LATE, label: `${Math.round(p * 100)}% chance late` } : p >= 0.3 ? { ...RISK_TIGHT, label: `${Math.round(p * 100)}% chance late` }
      : { ...RISK_OK, label: `${Math.round(p * 100)}% chance late` } };
}

/** An alternative's arrival if it were ordered today: the typical manufacturing time for the category plus shipping. */
function altRow(a: Alternative, band: { low_weeks: number; high_weeks: number } | null | undefined, need: number | null): CmpRow {
  const mid = band ? (band.low_weeks + band.high_weeks) / 2 : null;
  const arrival = mid != null ? Date.now() + (mid * 7 + TRANSIT_DAYS) * DAY : null;
  const slack = arrival != null && need != null ? (need - arrival) / DAY : null;
  const risk = !a.all_mandatory_met ? RISK_SPEC : slack == null ? RISK_NA : slack < 0 ? RISK_LATE : slack < 14 ? RISK_TIGHT : RISK_OK;
  return { key: a.product, name: a.manufacturer || a.product, product: a.product, current: false, alt: a, mustHaves: a.all_mandatory_met,
    match: a.requirements_met / Math.max(1, a.requirements_total), lead: band ? `${band.low_weeks}–${band.high_weeks} wk` : "", arrival, risk };
}

/** The row to recommend: stay with the current supplier when it is on track or nothing better fits, else the best
 *  alternative that meets every must-have and fits the date. */
function recommend(rows: CmpRow[], rk: RiskResult | null): string {
  if (!rk || rk.p_late < 0.3) return "current";
  const best = rows.filter((r) => !r.current && r.mustHaves && r.risk !== RISK_LATE && r.risk !== RISK_NA)
    .sort((a, b) => (a.risk === RISK_OK ? 0 : 1) - (b.risk === RISK_OK ? 0 : 1) || (b.match ?? 0) - (a.match ?? 0))[0];
  return best?.key ?? "current";
}

/** Delivery against the date needed on one shared scale: a dot at the arrival, a line at the date needed. */
function DateBar({ at, need, lo, hi }: { at: number | null; need: number | null; lo: number; hi: number }) {
  const { t } = useApp();
  if (at == null || need == null) return <span className="na">{t("Not known yet")}</span>;
  const x = (v: number) => Math.max(0, Math.min(100, ((v - lo) / Math.max(1, hi - lo)) * 100));
  const d = Math.round((at - need) / DAY);
  return (
    <span className={`al-date ${d > 0 ? "late" : d > -14 ? "tight" : "ok"}`}>
      <span className="al-date-trk" aria-hidden="true"><span className="al-date-fill" style={{ left: `${Math.min(x(at), x(need))}%`, width: `${Math.abs(x(at) - x(need))}%` }} />
        <span className="al-date-need" style={{ left: `${x(need)}%` }} /><span className="al-date-dot" style={{ left: `${x(at)}%` }} /></span>
      <small>{niceDate(new Date(at).toISOString())} · {d > 0 ? `${d} ${t("days late")}` : d === 0 ? t("on the day") : `${-d} ${t("days early")}`}</small>
    </span>);
}

function AltChecks({ a }: { a: Alternative }) {
  const { t } = useApp();
  return (
    <div className="al-detail">
      <div className="it-tags">{a.all_mandatory_met ? <Chip label={t("Meets all must-haves")} cls="ok" /> : <Chip label={t("Falls short")} cls="bad" />}
        {a.needs_review.map((x) => <Chip key={x} label={`${t("Check")}: ${x}`} cls="warn" />)}</div>
      <ul className="it-altchecks">{a.checks.map((c, i) => { const v = verdict(c.verdict); return (
        <li key={i}><span className="grow">{c.parameter}<span className="small muted"> · {c.spec}</span></span><Chip label={t(v.label)} cls={v.tone} /></li>); })}</ul>
    </div>);
}

interface RowProps { r: CmpRow; rec: boolean; open: boolean; toggle: () => void; need: number | null; lo: number; hi: number }

/** Spec match as one number with a thin bar: "100% · 6 of 6 checks". */
function SpecMatch({ r }: { r: CmpRow }) {
  const { t } = useApp();
  if (r.match == null) return <span className="al-spec cur"><b>{t("Approved")}</b><small>{t("current order")}</small></span>;
  const a = r.alt as Alternative;
  return (<span className={`al-spec ${r.mustHaves ? "ok" : "bad"}`}><b>{Math.round(r.match * 100)}%</b>
    <span className="al-spec-bar" aria-hidden="true"><span style={{ width: `${Math.round(r.match * 100)}%` }} /></span>
    <small>{a.requirements_met} {t("of")} {a.requirements_total} {t("checks met")}</small></span>);
}

function CmpTr({ r, rec, open, toggle, need, lo, hi, late }: RowProps & { late: boolean }) {
  const { t } = useApp();
  const can = !!r.alt;
  const key = (e: KeyboardEvent<HTMLTableRowElement>) => { if (can && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); toggle(); } };
  const recLabel = rec && r.current && late ? t("No better option yet") : t("Recommended");
  return (
    <Fragment>
      <tr className={`al-row ${r.current ? "cur" : ""} ${rec ? (r.current && late ? "recwarn" : "rec") : ""} ${can ? "clickable" : ""} ${open ? "open" : ""}`} onClick={can ? toggle : undefined}
        onKeyDown={can ? key : undefined} tabIndex={can ? 0 : undefined} aria-expanded={can ? open : undefined}>
        <td><span className="al-who"><SupplierAvatar name={r.name} /><span className="u-min0"><b>{r.name}</b>
          <span className="pk2-sub">{r.product}</span>
          {(r.current || rec) && <span className="al-tags">{r.current && <span className="al-tag cur">{t("Current")}</span>}
            {rec && <span className={`al-tag rec ${r.current && late ? "warn" : ""}`}><Icon name="star" size={11} />{recLabel}</span>}</span>}</span></span></td>
        <td className="nowrap">{r.lead ? r.lead.replace("wk", t("weeks")) : <span className="na">{t("Not known")}</span>}</td>
        <td><DateBar at={r.arrival} need={need} lo={lo} hi={hi} /></td>
        <td><span className={`al-pill hue-${r.risk.hue}`}><Icon name={r.risk.icon} size={12} />{t(r.risk.label)}</span></td>
        <td><SpecMatch r={r} /></td>
        <td>{r.current ? <span className="small muted">{t("As ordered")}</span> : <span className="al-pill hue-sky"><Icon name="mail" size={12} />{t("Ask for a quote")}</span>}</td>
        <td className="exp">{can && <Icon name={open ? "chevronDown" : "chevronRight"} size={15} />}</td></tr>
      {open && r.alt && <tr className="detail-row"><td colSpan={7}><div className="row-detail"><AltChecks a={r.alt} /></div></td></tr>}
    </Fragment>);
}

function summaryOf(rows: CmpRow[], recKey: string, rk: RiskResult | null, t: (k: string) => string): string {
  const fit = rows.filter((r) => !r.current && r.mustHaves).length;
  const rec = rows.find((r) => r.key === recKey);
  const lead = !rk ? t("There is no delivery estimate for the current supplier yet.")
    : rk.p_late < 0.3 ? t("The current supplier is on track.") : `${t("The current supplier has a")} ${Math.round(rk.p_late * 100)}% ${t("chance of arriving late.")}`;
  const alts = `${fit} ${t("of")} ${rows.length - 1} ${t(rows.length - 1 === 1 ? "alternative meets" : "alternatives meet")} ${t("every must-have.")}`;
  const advice = rec && !rec.current ? `${t("Best backup")}: ${rec.product}${rec.alt?.manufacturer ? ` (${rec.alt.manufacturer})` : ""}.` : t("Recommendation: stay with the current supplier.");
  return `${lead} ${alts} ${advice}`;
}

function CompareTable({ it, rk, e }: { it: ItemDetail; rk: RiskResult | null; e: AlternativesEnvelope }) {
  const { t } = useApp();
  const [open, setOpen] = useState<string | null>(null);
  const need = it.required_on_site ? new Date(it.required_on_site).getTime() : null;
  const alts = [...e.result.alternatives].sort((a, b) => Number(b.all_mandatory_met) - Number(a.all_mandatory_met) || b.requirements_met - a.requirements_met);
  const rows = [currentRow(it, rk), ...alts.map((a) => altRow(a, e.result.category_lead_time, need))];
  const recKey = recommend(rows, rk);
  const times = [need, ...rows.map((r) => r.arrival)].filter((v): v is number => v != null);
  const lo = Math.min(...times) - 20 * DAY, hi = Math.max(...times) + 20 * DAY;
  const { slice, pager } = usePaged(rows, 10, "suppliers");
  return (
    <section className="x-card al-card" aria-labelledby="al-h">
      <div className="al-sum"><span className="al-sum-ic"><Icon name="sparkles" size={18} /></span>
        <div className="u-min0 grow"><h3 id="al-h">{t("Current supplier against the alternatives")}</h3><p className="u-m0">{summaryOf(rows, recKey, rk, t)}</p></div>
        {e.result.category_lead_time && <span className="chip info nowrap"><Icon name="clock" size={12} />{t("Typical build")}: {e.result.category_lead_time.low_weeks}–{e.result.category_lead_time.high_weeks} {t("weeks")}</span>}</div>
      <div className="tablewrap" tabIndex={0}><table className="dt al-t">
        <thead><tr><th>{t("Supplier")}</th><th>{t("Build time")}</th><th>{t("Arrival against the date needed")}</th><th>{t("Delivery risk")}</th>
          <th>{t("Spec match")}</th><th>{t("Price")}</th><th className="u-w-36"><span className="sr-only">{t("Details")}</span></th></tr></thead>
        <tbody>{slice.map((r) => <CmpTr key={r.key} r={r} rec={r.key === recKey} open={open === r.key} toggle={() => setOpen(open === r.key ? null : r.key)} need={need} lo={lo} hi={hi}
          late={!!rk && rk.p_late >= 0.3} />)}</tbody>
      </table></div>
      {pager}
      <p className="small muted al-note"><Icon name="info" size={13} />{t("Alternatives' build time is the typical time for this category; their dates assume an order today and about a month of shipping. Prices need a quote.")}</p>
    </section>);
}

export function AlternativesTab({ it, rk }: { it: ItemDetail; rk: RiskResult | null }) {
  const { t, toast } = useApp();
  const [alt, setAlt] = useState<AlternativesEnvelope | null>(null);
  const [busy, setBusy] = useState(false);
  const e = alt || it.alternatives;
  const find = async () => { setBusy(true); try { setAlt(await api<AlternativesEnvelope>(`/items/${it.id}/alternatives`)); } catch (er) { toast(errorText(er), "bad"); } finally { setBusy(false); } };
  if (!e) return (
    <div className="card" id="alts"><Empty icon="layers" tone="info" title={t("No alternatives searched yet")}
      hint={rk && rk.p_late >= 0.3 ? t("This item may be late. See which other products could meet your specification.") : t("Search other products that meet your specification, in case you need a backup.")}
      action={<button id="see-alt" disabled={busy} onClick={find}><Icon name="sparkles" size={16} />{t(busy ? "Searching…" : "Find alternatives")}</button>} /></div>);
  const r = e.result;
  return (
    <div className="stack" id="alts">
      {r.alternatives.length ? <CompareTable it={it} rk={rk} e={e} />
        : <div className="card"><Empty icon="layers" tone="grey" title={t("No matching products found")} hint={plain(e.summary)} /></div>}
      {r.request_draft && <details className="card draft"><summary><Icon name="mail" size={14} />{t("Draft request to suppliers")}</summary>
        <b>{r.request_draft.subject}</b><pre className="small u-prewrap">{r.request_draft.body}</pre></details>}
    </div>);
}

/** Leftover codes such as NOT_READY read as words. */
const words = (s: string): string => plain(s).replace(/\b[A-Z]{2,}(?:_[A-Z]+)+\b/g, (w) => w.toLowerCase().replace(/_/g, " "));

const AGENT_ICON: Record<string, [IconName, string]> = {
  A1: ["mail", "iris"], A2: ["shield", "violet"], A3: ["scale", "iris"], A4: ["file", "teal"], A5: ["factory", "info"],
  A6: ["globe", "warn"], A7: ["truck", "bad"], A8: ["layers", "ok"], A9: ["search", "info"],
};

export function HistoryTab({ pp }: { pp: PassportEvent[] }) {
  const { t, locale } = useApp();
  if (!pp.length) return <div className="card"><Empty icon="history" tone="grey" title={t("Nothing has happened to this item yet.")} /></div>;
  const days = new Map<string, PassportEvent[]>();
  [...pp].reverse().forEach((e) => { const k = e.at.slice(0, 10); days.set(k, [...(days.get(k) || []), e]); });
  return (
    <div className="card it-history">
      {[...days.entries()].map(([day, evs]) => (
        <section key={day} className="it-day"><h3 className="it-day-h">{niceDate(day, locale)}</h3>
          <ol className="it-tline">{evs.map((e, i) => { const [icon, tone] = AGENT_ICON[agentCode(e.agent)] || ["activity", "grey"]; return (
            <li key={i}><span className={`ptile ${tone}`}><Icon name={icon} size={15} /></span>
              <div className="grow u-min0"><div className="it-ev"><b>{t(eventLabel(e.event))}</b>
                <span className="small muted">{new Date(e.at).toLocaleTimeString(locale, { hour: "numeric", minute: "2-digit" })} · {assistantName(e.agent)}</span></div>
                <p className="small u-m0">{words(e.summary)}</p></div></li>); })}</ol></section>))}
    </div>);
}
