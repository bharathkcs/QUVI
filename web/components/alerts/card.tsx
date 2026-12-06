"use client";
/** One alert as a table row: severity pill, what happened and where, the equipment it touches, the expected delay, a
 *  status pill and the actions. Clicking the row opens its details inline below: the full message, what it would do to
 *  each item (for scenarios you created) and any notes. */
import Link from "next/link";
import { api } from "@/lib/api";
import { useApp } from "@/lib/app";
import { humanize, niceDate } from "@/lib/humanize";
import { Icon, IconName } from "../icons";
import { Column, Hi } from "../table";
import { useFmtDate } from "../ui";
import { categoryOf, cleanMsg, delayDays, extraDays, headline, pctText, ScenarioImpact, SEV_LABEL, sevBand, ShownAlert, statusLabel, whereOf } from "./model";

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

function AlertActions({ a, act }: { a: ShownAlert; act: Act }) {
  const { t, confirm } = useApp();
  const remove = async () => {
    if (await confirm({ title: t("Remove this alert?"), body: t("It is deleted for everyone on this project. This cannot be undone."), confirmLabel: t("Remove"), danger: true }))
      await act(() => api(`/alerts/${a.id}/custom`, { method: "DELETE" }), t("Alert removed."));
  };
  return (
    <div className="al-acts">
      {a.status === "open" && <>
        <button className="sm" data-ack={a.id} title={t("I have dealt with this")} onClick={() => act(() => api(`/alerts/${a.id}/ack`, { method: "POST" }), t("Marked as handled."))}>
          <Icon name="check" size={14} />{t("Mark handled")}</button>
        <button className="ghost sm icon" data-snooze={a.id} title={t("Remind me in 4 hours")} aria-label={t("Remind me later")}
          onClick={() => act(() => api(`/alerts/${a.id}/snooze`, { method: "POST", body: { hours: 4 } }), t("We'll remind you in 4 hours."))}>
          <Icon name="clock" size={14} /></button></>}
      {a.custom && <button className="ghost sm icon danger-text" data-remove={a.id} title={t("Remove")} aria-label={t("Remove")} onClick={remove}><Icon name="trash" size={14} /></button>}
    </div>);
}

/** Inline details under the row: what happened, the category and time, the impact on each item, notes. */
export function AlertDetail({ a }: { a: ShownAlert }) {
  const { t } = useApp();
  const fmt = useFmtDate();
  const cat = categoryOf(a.scenario?.category ?? a.event?.category);
  const impact = a.scenario?.impact || [];
  const body = a.scenario?.description || cleanMsg(a.message);
  return (
    <div className="al-detail">
      <p>{body}</p>
      <div className="al-meta small muted">
        {cat ? <span><Icon name={cat.icon} size={13} />{t(cat.label)}</span> : a.event?.category ? <span>{humanize(a.event.category)}</span> : null}
        <span><Icon name="clock" size={13} />{fmt(a.created_at)}</span>
        {a.custom ? <span><Icon name="users" size={13} />{t(a.scenario?.kind === "what_if" ? "What-if by" : "Reported by")} {a.scenario?.created_by || t("your team")}</span>
          : a.event?.sources_count ? <span><Icon name="globe" size={13} />{a.event.sources_count} {t("news sources")}</span> : null}
      </div>
      {impact.length > 0 && <><h4>{t("Estimated impact on your equipment")}</h4><ul className="al-impact">{impact.map((x) => <Impact key={x.code} x={x} />)}</ul>
        <p className="small muted">{t("An estimate: the latest delivery forecast moved by the extra days. Saved forecasts are not changed.")}</p></>}
      {a.scenario?.notes && <p className="small"><b>{t("Notes")}:</b> {a.scenario.notes}</p>}
    </div>);
}

const STATUS_ICON: Record<string, IconName> = { open: "bell", snoozed: "clock", handled: "check", resolved: "checkCircle" };

/** Table columns for the alert list. `q` is the search text, highlighted in the headline. */
export function useAlertColumns(itemId: Record<string, string>, act: Act, q: string): Column<ShownAlert>[] {
  const { t } = useApp();
  const needle = q.trim();
  return [
    { key: "sev", header: t("Severity"), sort: (a) => a.severity, width: 120, cell: (a) => { const b = sevBand(a.severity); return (
      <span className="al-sevc"><span className={`al-tag ${b}`}><Icon name="alert" size={11} strokeWidth={2.4} />{t(SEV_LABEL[b])}</span>
        <span className="small muted">{t("Severity")} {a.severity}</span></span>); } },
    { key: "what", header: t("Alert"), sort: (a) => headline(a), cell: (a) => { const where = whereOf(a); return (
      <div className="al-what">
        <b><Hi text={headline(a)} q={needle} /></b>
        <span className="al-sub small muted">
          {where && <span><Icon name="pin" size={12} />{where}</span>}
          {a.scenario?.kind === "what_if" ? <span className="al-tag whatif"><Icon name="sliders" size={11} />{t("What-if")}</span>
            : <span><Icon name={a.custom ? "users" : "globe"} size={12} />{t(a.custom ? "Your team" : "Route watch")}</span>}
        </span>
      </div>); } },
    { key: "items", header: t("Equipment"), cell: (a) => { const items = a.affected_items || []; return items.length
      ? <span className="al-items">{items.map((c) => itemId[c] ? <Link key={c} href={`/item/?id=${itemId[c]}`} className="code-tag">{c}</Link> : <span key={c} className="code-tag">{c}</span>)}</span>
      : <span className="muted small">{t("None on your routes")}</span>; } },
    { key: "delay", header: t("Extra delay"), align: "right", sort: (a) => delayDays(a) || null,
      cell: (a) => { const d = extraDays(a); return d ? <b className="nowrap">{d} {t("days")}</b> : <span className="muted small">{t("Not estimated")}</span>; } },
    { key: "st", header: t("Status"), sort: (a) => a.status,
      cell: (a) => <span className={`al-tag st-${a.status}`}><Icon name={STATUS_ICON[a.status] ?? "check"} size={11} strokeWidth={2.4} />{t(statusLabel(a.status))}</span> },
    { key: "act", header: <span className="sr-only">{t("Actions")}</span>, align: "right", cell: (a) => <AlertActions a={a} act={act} /> },
  ];
}
