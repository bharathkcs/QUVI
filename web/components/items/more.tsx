"use client";
/** Alternatives (product cards with how well each matches) and History (a timeline grouped by day). */
import { useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp } from "@/lib/app";
import type { Alternative, AlternativesEnvelope, ItemDetail, PassportEvent, RiskResult } from "@/lib/models";
import { agentCode, assistantName, eventLabel, niceDate, plain, verdict } from "@/lib/humanize";
import { Ring } from "../charts";
import { Icon, IconName } from "../icons";
import { Chip, Empty } from "../ui";

function AltCard({ a }: { a: Alternative }) {
  const { t } = useApp();
  const [open, setOpen] = useState(false);
  const share = a.requirements_met / Math.max(1, a.requirements_total);
  return (
    <li className={`it-alt ${a.all_mandatory_met ? "ok" : "bad"}`}>
      <div className="it-alt-top">
        <Ring value={share} size={58} stroke={6} color={a.all_mandatory_met ? "var(--c-green)" : "var(--c-rose)"} label={`${Math.round(share * 100)}% ${t("match")}`} />
        <div className="grow u-min0"><b className="it-alt-name">{a.product}</b>
          <span className="small muted">{a.manufacturer ? `${t("by")} ${a.manufacturer}` : t("Manufacturer not stated")}</span>
          <span className="small">{a.requirements_met} {t("of")} {a.requirements_total} {t("requirements met")}</span></div>
      </div>
      <div className="it-tags">{a.all_mandatory_met ? <Chip label={t("Meets all must-haves")} cls="ok" /> : <Chip label={t("Falls short")} cls="bad" />}
        {a.needs_review.map((x) => <Chip key={x} label={`${t("Check")}: ${x}`} cls="warn" />)}</div>
      <button type="button" className="subtle sm" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name={open ? "chevronUp" : "chevronDown"} size={14} />{t(open ? "Hide the checks" : "See every check")}</button>
      {open && <ul className="it-altchecks">{a.checks.map((c, i) => { const v = verdict(c.verdict); return (
        <li key={i}><span className="grow">{c.parameter}<span className="small muted"> · {c.spec}</span></span><Chip label={t(v.label)} cls={v.tone} /></li>); })}</ul>}
    </li>);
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
      <div className="it-tabbar"><p className="u-m0">{plain(e.summary)}</p>
        {r.category_lead_time && <span className="chip info"><Icon name="clock" size={12} />{t("Typical manufacturing")}: {r.category_lead_time.low_weeks}–{r.category_lead_time.high_weeks} {t("weeks")}</span>}</div>
      {r.alternatives.length ? <ul className="it-alts">{[...r.alternatives].sort((a, b) => Number(b.all_mandatory_met) - Number(a.all_mandatory_met)
        || b.requirements_met - a.requirements_met).map((a) => <AltCard key={a.product} a={a} />)}</ul>
        : <div className="card"><Empty icon="layers" tone="grey" title={t("No matching products found")} /></div>}
      {r.request_draft && <details className="card draft"><summary><Icon name="mail" size={14} />{t("Draft request to suppliers")}</summary>
        <b>{r.request_draft.subject}</b><pre className="small u-prewrap">{r.request_draft.body}</pre></details>}
    </div>);
}

/** Leftover codes such as NOT_READY read as words. */
const words = (s: string): string => plain(s).replace(/\b[A-Z]{2,}(?:_[A-Z]+)+\b/g, (w) => w.toLowerCase().replace(/_/g, " "));

const AGENT_ICON: Record<string, [IconName, string]> = {
  A1: ["mail", "iris"], A2: ["shield", "violet"], A3: ["scale", "iris"], A4: ["file", "teal"], A5: ["factory", "info"],
  A6: ["globe", "warn"], A7: ["truck", "bad"], A8: ["layers", "ok"],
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
