"use client";
/** Equipment tracker header, compact: title and one plain sentence; the delivery-risk mix as one bar whose legend chips
 *  filter the table; and one slim row of facts (in manufacturing, in transit, next needed on site, documents to fix,
 *  average chance late). Everything fits in about the height of two table rows. */
import Link from "next/link";
import { useApp } from "@/lib/app";
import type { ItemRow } from "@/lib/models";
import { niceDate } from "@/lib/humanize";
import { Icon, IconName } from "../icons";

export type Band = "late" | "watch" | "ok" | "none";
export const bandOf = (i: { risk?: { p_late: number } | null }): Band => (!i.risk ? "none" : i.risk.p_late >= 0.6 ? "late" : i.risk.p_late >= 0.3 ? "watch" : "ok");
export const BAND: Record<Band, [string, string]> = { late: ["Likely late", "bad"], watch: ["At risk", "warn"], ok: ["On track", "ok"], none: ["No estimate yet", "grey"] };
const BAND_HUE: Record<Band, string> = { late: "rose", watch: "amber", ok: "green", none: "none" };
const BAND_TIP: Record<Band, string> = { late: "60% or higher chance of arriving late", watch: "30–60% chance of arriving late", ok: "below 30% chance of arriving late", none: "no estimate yet" };
const BANDS: Band[] = ["late", "watch", "ok", "none"];
const MAKING = new Set(["Manufacturing", "Factory test"]);
const MOVING = new Set(["Dispatched", "In transit", "Customs"]);

interface Fact { icon: IconName; hue: string; value: string; label: string; href?: string; title?: string }

function nextNeeded(its: ItemRow[]): ItemRow | undefined {
  const now = Date.now();
  return its.filter((i) => i.required_on_site && new Date(i.required_on_site).getTime() >= now)
    .sort((a, b) => String(a.required_on_site).localeCompare(String(b.required_on_site)))[0];
}

function facts(its: ItemRow[], stages: Record<string, string>, t: (k: string) => string): Fact[] {
  const known = Object.keys(stages).length > 0;
  const count = (s: Set<string>) => (known ? String(its.filter((i) => s.has(stages[i.id] || "")).length) : "…");
  const next = nextNeeded(its);
  const docs = its.filter((i) => i.submittal_state === "rejected").length;
  const est = its.filter((i) => i.risk);
  const avg = est.length ? Math.round((est.reduce((s, i) => s + (i.risk?.p_late ?? 0), 0) / est.length) * 100) : null;
  return [
    { icon: "factory", hue: "violet", value: count(MAKING), label: t("in manufacturing") },
    { icon: "truck", hue: "sky", value: count(MOVING), label: t("in transit") },
    { icon: "calendar", hue: "teal", value: next ? next.code : "—", label: next ? `${t("needed")} ${niceDate(next.required_on_site)}` : t("nothing due"),
      href: next ? `/item/?id=${next.id}` : undefined, title: t("Next item needed on site") },
    { icon: "file", hue: docs ? "rose" : "green", value: String(docs), label: t(docs === 1 ? "document to fix" : "documents to fix") },
    { icon: "gauge", hue: "amber", value: avg == null ? "—" : `${avg}%`, label: t("average chance late") },
  ];
}

interface HeaderProps { its: ItemRow[]; band: string | null; onBand: (b: string | null) => void; stages?: Record<string, string> }

export function ItemsHeader({ its, band, onBand, stages = {} }: HeaderProps) {
  const { t } = useApp();
  const n = (b: Band) => its.filter((i) => bandOf(i) === b).length;
  const total = Math.max(1, its.length);
  const late = n("late");
  return (
    <header className="ith2">
      <div className="ith2-top">
        <span className="ith2-ic" aria-hidden="true"><Icon name="box" size={18} /></span>
        <div className="u-min0"><h1>{t("Equipment tracker")}</h1>
          <p>{late ? <><b>{late}</b> {t(late === 1 ? "item is likely to arrive late." : "items are likely to arrive late.")}</> : t("Nothing is likely to arrive late.")}{" "}
            {t("Where each item is, when it arrives and whether its documents are approved.")}</p></div>
      </div>
      <div className="ith2-row">
        <div className="ith2-risk">
          <span className="ith2-lab">{t("Delivery risk")} · {its.length} {t("items")}</span>
          <div className="ith2-bar" aria-hidden="true">{BANDS.filter((b) => n(b) > 0).map((b) => (
            <span key={b} className={`hue-${BAND_HUE[b]} ${band && band !== b ? "dim" : ""}`} style={{ flexGrow: n(b) / total }} />))}</div>
          <ul className="ith2-chips">{BANDS.map((b) => (
            <li key={b}><button type="button" className={`hue-${BAND_HUE[b]}`} aria-pressed={band === b} title={t(BAND_TIP[b])} onClick={() => onBand(band === b ? null : b)}>
              <i aria-hidden="true" />{t(BAND[b][0])}<b>{n(b)}</b></button></li>))}</ul>
        </div>
        <ul className="ith2-facts">{facts(its, stages, t).map((f) => {
          const body = <><span className="ith2-fic"><Icon name={f.icon} size={15} /></span><span className="u-min0"><b>{f.value}</b><small>{f.label}</small></span></>;
          return <li key={f.label} className={`hue-${f.hue}`} title={f.title}>{f.href ? <Link href={f.href}>{body}</Link> : <div>{body}</div>}</li>; })}</ul>
      </div>
    </header>);
}
