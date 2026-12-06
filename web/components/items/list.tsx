"use client";
/** The equipment tracker list: headline tiles, the critical path, and every item as a rich row with a live journey
 *  track (the transport mode moving from order to site), its documents state and the chance of arriving late. */
import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import type { ItemRow } from "@/lib/models";
import { niceDate, submittalState } from "@/lib/humanize";
import { CriticalPathPanel } from "../gantt";
import { Icon } from "../icons";
import { ErrorCard, Skeleton } from "../ui";
import { Badge, KpiStrip, PageTitle, toneOf } from "../x";
import { Column, DataTable, Hi } from "../table";
import { MiniTrack } from "./journey";
import { currentStage, ItemFull, Mode, modeOf, MODE_ICON, MODE_LABEL, overallProgress, riskOf, stagesOf } from "./model";

type Band = "late" | "watch" | "ok" | "none";
const bandOf = (i: { risk?: { p_late: number } | null }): Band => (!i.risk ? "none" : i.risk.p_late >= 0.6 ? "late" : i.risk.p_late >= 0.3 ? "watch" : "ok");
const BAND: Record<Band, [string, string]> = { late: ["Likely late", "bad"], watch: ["At risk", "warn"], ok: ["On track", "ok"], none: ["No estimate yet", "grey"] };
const DETAIL_CAP = 60;

interface Trip { mode: Mode; progress: number | null; stage: string }

/** Journey position per item, from each item's details (fetched in parallel after the list; capped for big projects). */
function useTrips(its: ItemRow[] | undefined): Record<string, Trip> {
  const [trips, setTrips] = useState<Record<string, Trip>>({});
  const key = (its || []).map((i) => i.id).join(",");
  useEffect(() => {
    if (!its?.length) return;
    let live = true;
    Promise.all(its.slice(0, DETAIL_CAP).map((i) => api<ItemFull>(`/items/${i.id}`).then((it): [string, Trip] => {
      const stages = stagesOf(it, riskOf(it), modeOf(it)), cur = currentStage(stages);
      const known = stages.some((s) => s.date);
      return [i.id, { mode: modeOf(it), progress: known ? overallProgress(stages) : null, stage: cur < 0 ? (known ? "Not ordered yet" : "Dates not known yet") : stages[cur].label }];
    }).catch((): [string, Trip] => [i.id, { mode: modeOf(i), progress: null, stage: "Dates not known yet" }])))
      .then((xs) => { if (live) setTrips(Object.fromEntries(xs)); });
    return () => { live = false; };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  return trips;
}

function useColumns(trips: Record<string, Trip>): Column<ItemRow>[] {
  const { t } = useApp();
  return [
    { key: "code", header: t("Item"), sort: (i) => i.code, text: (i) => `${i.code} ${i.name}`,
      cell: (i, q) => { const m = trips[i.id]?.mode ?? modeOf(i); return <div className="it-cell">
        <span className={`it-mode mode-${m}`} title={t(MODE_LABEL[m])}><Icon name={MODE_ICON[m]} size={16} /></span>
        <div className="u-min0"><Link href={`/item/?id=${i.id}`} className="strong"><Hi text={i.code} q={q} /></Link><div className="small muted"><Hi text={i.name} q={q} /></div></div></div>; } },
    { key: "vendor", header: t("Supplier"), sort: (i) => i.vendor || "",
      cell: (i, q) => i.vendor ? <Hi text={i.vendor} q={q} /> : <span className="na">{t("Not chosen yet")}</span> },
    { key: "trip", header: t("Journey"), text: (i) => trips[i.id]?.stage || "",
      tip: t("Where the item most likely is today, from order to delivery on site."),
      cell: (i) => { const tr = trips[i.id]; return <div className="it-trip">
        <MiniTrack progress={tr?.progress ?? null} mode={tr?.mode ?? modeOf(i)} tone={BAND[bandOf(i)][1]} label={tr ? t(tr.stage) : t("Loading")} />
        <span className="small muted">{tr ? t(tr.stage) : "…"}</span></div>; } },
    { key: "ros", header: t("Needed on site"), sort: (i) => i.required_on_site || "", text: (i) => i.required_on_site || "",
      tip: t("The date the item must be on site to keep the project schedule."),
      cell: (i) => i.date_needed ? <Badge tone="attn">{t("Date missing")}</Badge> : <div className="nowrap">{niceDate(i.required_on_site)}<div className="small muted">{inDays(i.required_on_site, t)}</div></div> },
    { key: "sub", header: t("Documents"), sort: (i) => i.submittal_state, filter: (i) => t(submittalState(i.submittal_state).label), text: (i) => submittalState(i.submittal_state).label,
      tip: t("Whether the supplier's technical documents (the submittal) meet your specification."),
      cell: (i) => { const s = submittalState(i.submittal_state === "not_submitted" ? "none" : i.submittal_state); return <Badge tone={toneOf(s.tone)}>{t(s.label)}</Badge>; } },
    { key: "risk", header: t("Chance late"), align: "right", sort: (i) => i.risk?.p_late ?? null, text: (i) => (i.risk ? `${Math.round(i.risk.p_late * 100)}%` : ""),
      tip: t("Out of thousands of simulated deliveries, how often the item arrives after the date it is needed."),
      filter: (i) => t(BAND[bandOf(i)][0]),
      cell: (i) => i.risk ? <div className="it-risk"><span className="x-pct"><span className="x-pct-bar"><span style={{ width: `${Math.round(i.risk.p_late * 100)}%` }} /></span>
        <b>{Math.round(i.risk.p_late * 100)}%</b></span><Badge tone={toneOf(BAND[bandOf(i)][1])}>{t(BAND[bandOf(i)][0])}</Badge></div>
        : <span className="na">{t("Not estimated")}</span> },
  ];
}

function RowDetail({ i }: { i: ItemRow }) {
  const { t } = useApp();
  const na = (s: string) => <span className="na">{t(s)}</span>;
  const route = [i.origin_city, ...(i.route || []).filter((x) => x !== i.origin_city)].filter(Boolean).join(" → ");
  return (
    <div className="detail-grid">
      <div><span>{t("Category")}</span><b>{i.category || na("Not specified")}{i.rating_class ? ` · ${i.rating_class}` : ""}</b></div>
      <div><span>{t("Supplier's quoted lead time")}</span><b>{i.quoted_lead_time_weeks ? `${i.quoted_lead_time_weeks} ${t("weeks")}` : na("Not quoted")}</b></div>
      <div><span>{t("Route")}</span><b>{route || na("Not known yet")}</b></div>
      <div><span>{t("Schedule float")}</span><b>{i.total_float_days != null ? `${i.total_float_days} ${t("days")}` : na("Not specified")}</b></div>
      <div className="detail-actions"><Link className="btn sm" href={`/item/?id=${i.id}`}>{t("Open full details")}<Icon name="arrowRight" size={13} /></Link>
        <Link className="btn ghost sm" href={`/item/?id=${i.id}#journey`}><Icon name="pin" size={13} />{t("Track the journey")}</Link></div>
    </div>);
}

/** "in 210 days" / "12 days ago" for a date. */
function inDays(d: string | null | undefined, t: (k: string) => string): string {
  if (!d) return "";
  const n = Math.round((new Date(d).getTime() - Date.now()) / 864e5);
  return n === 0 ? t("today") : n > 0 ? `${t("in")} ${n} ${t(n === 1 ? "day" : "days")}` : `${-n} ${t(-n === 1 ? "day ago" : "days ago")}`;
}

export function ItemsView() {
  const { t, project, tick } = useApp();
  const [its, err, reload] = useLoad(() => api<ItemRow[]>(`/projects/${project?.id ?? ""}/items`), [project?.id, tick]);
  const [risk] = useState(() => (typeof window === "undefined" ? null : new URLSearchParams(location.search).get("risk")));
  const trips = useTrips(its);
  const cols = useColumns(trips);
  if (err) return <ErrorCard err={err} retry={reload} />;
  if (!its) return <Skeleton rows={1} height={320} />;
  const n = (b: Band) => its.filter((i) => bandOf(i) === b).length;
  const docs = its.filter((i) => i.submittal_state === "rejected").length;
  return (
    <><PageTitle title={t("Equipment tracker")}
        sub={t("Every long-lead item you are buying: where it is, when it will arrive, how likely it is to be late, and whether the supplier's documents are approved.")} />
      <KpiStrip label={t("Equipment at a glance")} items={[
        { label: t("Items tracked"), value: its.length, hint: t("long-lead equipment") },
        { label: t("Likely late"), value: n("late"), hint: t("60% or higher chance"), href: "/items/?risk=late", strong: n("late") > 0 },
        { label: t("At risk"), value: n("watch"), hint: t("30–60% chance"), href: "/items/?risk=watch" },
        { label: t("On track"), value: n("ok"), hint: t("below 30% chance"), href: "/items/?risk=ok" },
        { label: t("Documents to fix"), value: docs, hint: t("need a resubmittal"), strong: docs > 0 },
      ]} />
      <section className="x-card it-list" aria-label={t("All equipment")}>
        <header className="x-card-h"><h2>{t("All equipment")}</h2><span className="x-count">{its.length}</span></header>
        <DataTable rows={its} columns={cols} rowKey={(i) => i.id} searchText={(i) => `${i.code} ${i.name} ${i.vendor || ""}`} searchPlaceholder={t("Search item or supplier")}
          initialFacet={risk || undefined} initialSort={{ key: "risk", dir: "desc" }} exportName="equipment" noun="items"
          facets={[{ key: "late", label: "Likely late", test: (i) => bandOf(i) === "late" }, { key: "watch", label: "At risk", test: (i) => bandOf(i) === "watch" },
            { key: "ok", label: "On track", test: (i) => bandOf(i) === "ok" }, { key: "none", label: "No estimate", test: (i) => bandOf(i) === "none" }]}
          expand={(i) => <RowDetail i={i} />} />
      </section>
      <CriticalPathPanel projectId={project?.id ?? ""} tick={tick} /></>);
}
