"use client";
/** One alert as a card: a severity badge on a coloured band, what happened and where, the equipment it touches, the
 *  expected delay, what it would do to each item (for scenarios you created), and the actions. */
import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";
import { useApp } from "@/lib/app";
import { humanize, niceDate } from "@/lib/humanize";
import { Icon } from "../icons";
import { useFmtDate } from "../ui";
import { categoryOf, cleanMsg, extraDays, headline, pctText, ScenarioImpact, SEV_LABEL, sevBand, ShownAlert, statusLabel } from "./model";

export type Act = (fn: () => Promise<unknown>, done?: string) => Promise<void>;

function Impact({ x }: { x: ScenarioImpact }) {
  const { t, locale } = useApp();
  if (!x.estimated) return <li><b className="mono">{x.code}</b> <span className="muted">{t(x.note || "No delivery estimate yet for this item.")}</span></li>;
  const worse = (x.p_late_after ?? 0) > (x.p_late_now ?? 0) + 0.005;
  return (
    <li><b className="mono">{x.code}</b>{" "}
      <span>{t("most likely arrival")} {niceDate(x.arrival_p50_now, locale)} <Icon name="arrowRight" size={11} /> <b>{niceDate(x.arrival_p50_after, locale)}</b></span>
      {x.p_late_after != null && <span className={`al-imp-risk ${worse ? "up" : ""}`}>{t("chance of being late")} {pctText(x.p_late_now) || t("unknown")}
        <Icon name="arrowRight" size={11} /> <b>{pctText(x.p_late_after)}</b></span>}
      {!!x.days_late_p50_after && <span className="al-imp-late">{x.days_late_p50_after} {t("days after the date needed on site")}</span>}
    </li>);
}

function Actions({ a, act }: { a: ShownAlert; act: Act }) {
  const { t, confirm } = useApp();
  const remove = async () => {
    if (await confirm({ title: t("Remove this alert?"), body: t("It is deleted for everyone on this project. This cannot be undone."), confirmLabel: t("Remove"), danger: true }))
      await act(() => api(`/alerts/${a.id}/custom`, { method: "DELETE" }), t("Alert removed."));
  };
  return (
    <div className="al-actions">
      {a.status === "open" && <>
        <button className="sm" data-ack={a.id} title={t("I have dealt with this")} onClick={() => act(() => api(`/alerts/${a.id}/ack`, { method: "POST" }), t("Marked as handled."))}>
          <Icon name="check" size={14} />{t("Mark handled")}</button>
        <button className="ghost sm" data-snooze={a.id} title={t("Remind me in 4 hours")}
          onClick={() => act(() => api(`/alerts/${a.id}/snooze`, { method: "POST", body: { hours: 4 } }), t("We'll remind you in 4 hours."))}>
          <Icon name="clock" size={14} />{t("Remind me later")}</button></>}
      {a.custom && <button className="ghost sm danger-text" data-remove={a.id} onClick={remove}><Icon name="trash" size={14} />{t("Remove")}</button>}
    </div>);
}

function Meta({ a }: { a: ShownAlert }) {
  const { t } = useApp();
  const fmt = useFmtDate();
  const cat = categoryOf(a.scenario?.category ?? a.event?.category);
  const where = a.scenario?.location || a.event?.location;
  return (
    <div className="al-meta">
      {where && <span><Icon name="pin" size={13} />{where}</span>}
      {cat ? <span><Icon name={cat.icon} size={13} />{t(cat.label)}</span> : a.event?.category ? <span>{humanize(a.event.category)}</span> : null}
      <span><Icon name="clock" size={13} />{fmt(a.created_at)}</span>
      {a.custom ? <span className="al-src team"><Icon name="users" size={13} />{t(a.scenario?.kind === "what_if" ? "What-if by" : "Reported by")} {a.scenario?.created_by || t("your team")}</span>
        : <span className="al-src feed"><Icon name="globe" size={13} />{a.event?.sources_count ? `${a.event.sources_count} ${t("news sources")}` : t("Route watch")}</span>}
    </div>);
}

export function AlertCard({ a, act, itemId }: { a: ShownAlert; act: Act; itemId: Record<string, string> }) {
  const { t } = useApp();
  const [open, setOpen] = useState(false);
  const band = sevBand(a.severity);
  const days = extraDays(a);
  const items = a.affected_items || [];
  const impact = a.scenario?.impact || [];
  const body = a.scenario?.description || (a.custom ? "" : cleanMsg(a.message));
  return (
    <article className={`al-card sev-${band} st-${a.status}`} aria-label={`${t(SEV_LABEL[band])}: ${headline(a)}`}>
      <div className="al-sev" aria-hidden="true"><b>{a.severity}</b><span>/10</span></div>
      <div className="al-main">
        <div className="al-top">
          <span className={`al-tag ${band}`}>{t(SEV_LABEL[band])}</span>
          {a.scenario?.kind === "what_if" && <span className="al-tag whatif"><Icon name="sliders" size={11} />{t("What-if")}</span>}
          <span className={`al-status ${a.status}`}>{t(statusLabel(a.status))}</span>
        </div>
        <h3 className="al-title">{headline(a)}</h3>
        <Meta a={a} />
        <div className="al-facts">
          <div><span>{t("Expected extra delay")}</span><b>{days ? `${days} ${t("days")}` : t("Not estimated")}</b></div>
          <div><span>{t("Equipment affected")}</span><b className="al-items">{items.length ? items.map((c) => itemId[c]
            ? <Link key={c} href={`/item/?id=${itemId[c]}`} className="code-tag">{c}</Link> : <span key={c} className="code-tag">{c}</span>) : t("None on your routes")}</b></div>
        </div>
        {(body || impact.length > 0 || a.scenario?.notes) && <button type="button" className="link small al-more" aria-expanded={open} onClick={() => setOpen(!open)}>
          {t(open ? "Hide details" : impact.length ? "Show details and impact" : "Show details")}<Icon name={open ? "chevronUp" : "chevronDown"} size={13} /></button>}
        {open && <div className="al-detail">
          {body && <p>{body}</p>}
          {impact.length > 0 && <><h4>{t("Estimated impact on your equipment")}</h4><ul className="al-impact">{impact.map((x) => <Impact key={x.code} x={x} />)}</ul>
            <p className="small muted">{t("An estimate: the latest delivery forecast moved by the extra days. Saved forecasts are not changed.")}</p></>}
          {a.scenario?.notes && <p className="small"><b>{t("Notes")}:</b> {a.scenario.notes}</p>}
        </div>}
      </div>
      <Actions a={a} act={act} />
    </article>);
}
