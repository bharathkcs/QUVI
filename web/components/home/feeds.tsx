"use client";
/** Home "Needs you" card (decisions and route alerts, at most HOME_ROWS rows) and the row components the
 *  Needs attention page reuses. */
import Link from "next/link";
import { api, beacon, errorText } from "@/lib/api";
import { useApp } from "@/lib/app";
import { Icon } from "../icons";
import type { Check, NeedRow } from "../views/home";
import { Badge, Section } from "../x";
import { HOME_ROWS } from "./insights";

/** Answers an "is this email a bid?" question in place. */
export function useDecide(reload: () => void) {
  const { t, toast } = useApp();
  return async (id: string, chosen: string) => {
    try { await api("/decisions", { method: "POST", body: { decision_id: id, chosen } }); beacon("decision", { type: "email_match" }); toast(t("Saved."), "ok"); reload(); }
    catch (e) { toast(errorText(e), "bad"); }
  };
}

export function NeedLine({ r, reload }: { r: NeedRow; reload: () => void }) {
  const { t } = useApp();
  const decide = useDecide(reload);
  return (
    <li className={`x-row hm-need ${r.tone}`}>
      <span className="x-ic"><Icon name={r.icon} size={16} /></span>
      <div className="x-row-t"><div className="x-row-title"><span className="ellipsis">{r.title}</span><Badge tone={r.tone}>{r.badge}</Badge></div>
        <div className="x-row-meta ellipsis">{r.meta}</div></div>
      {r.decision ? <div className="row u-gap-6">{(r.decision.subject.options || []).slice(0, 2).map((o) => <button key={o} className="ghost sm" onClick={() => decide(r.key, o)}>{t("Yes")}, {o}</button>)}
        <button className="ghost sm" onClick={() => decide(r.key, "not_a_bid")}>{t("Not a bid")}</button></div>
        : r.href && <Link className="btn ghost sm" href={r.href}>{t("Open")}</Link>}
    </li>);
}

export function CheckLine({ c }: { c: Check }) {
  const { t } = useApp();
  return (
    <li className="x-row">
      <span className={`x-ic ${c.tone === "ok" ? "" : "solid"}`}><Icon name={c.tone === "ok" ? "check" : c.tone === "bad" ? "alert" : "info"} size={16} /></span>
      <div className="x-row-t"><div className="x-row-title"><span className="ellipsis">{c.title}</span></div><div className="x-row-meta ellipsis">{c.sub}</div></div>
      <Link className="btn ghost sm" href={c.href}>{t(c.cta)}</Link>
    </li>);
}

export function NeedsYou({ needs, reload }: { needs: NeedRow[]; reload: () => void }) {
  const { t } = useApp();
  return (
    <Section id="w-needs-you" className="hm-card hue-amber" title={t("Needs you")} total={needs.length} href="/attention/#needs">
      {needs.length ? <ul className="x-rows">{needs.slice(0, HOME_ROWS).map((r) => <NeedLine key={r.key} r={r} reload={reload} />)}</ul>
        : <div className="hm-clear"><span className="hm-clear-ic"><Icon name="checkCircle" size={26} /></span>
          <b>{t("You're all caught up")}</b><span>{t("New decisions and alerts will show up here.")}</span></div>}
    </Section>);
}
