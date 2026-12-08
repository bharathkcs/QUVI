"use client";
/** The equipment tracker list: the header card (risk mix and key facts), every item as a rich row with a live journey
 *  track, its documents state and the chance of arriving late, an inline detail per row, then the critical path. */
import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import type { ItemRow } from "@/lib/models";
import { niceDate, submittalState } from "@/lib/humanize";
import { CriticalPathPanel } from "../gantt";
import { Icon, IconName } from "../icons";
import { ErrorCard, Skeleton } from "../ui";
import { Badge, toneOf } from "../x";
import { FactTile, FactTiles, SupplierAvatar } from "../packages/pkg-ui";
import { BAND, bandOf, ItemsHeader } from "./list-head";
import { Column, DataTable, Hi } from "../table";
import { MiniTrack } from "./journey";
import { currentStage, ItemFull, Mode, modeOf, MODE_ICON, MODE_LABEL, overallProgress, riskOf, stagesOf } from "./model";
import { TrackerUpload } from "./upload";
import { EtaForm } from "./eta";

const DETAIL_CAP = 60;

interface Trip { mode: Mode; progress: number | null; stage: string; stages: [string, boolean][] }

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
      return [i.id, { mode: modeOf(it), progress: known ? overallProgress(stages) : null, stage: cur < 0 ? (known ? "Not ordered yet" : "Dates not known yet") : stages[cur].label,
        stages: stages.map((x, k): [string, boolean] => [x.label, k <= cur]) }];
    }).catch((): [string, Trip] => [i.id, { mode: modeOf(i), progress: null, stage: "Dates not known yet", stages: [] }])))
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
      cell: (i, q) => i.vendor ? <span className="pk2-who"><SupplierAvatar name={i.vendor} /><Hi text={i.vendor} q={q} /></span> : <span className="na">{t("Not chosen yet")}</span> },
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
      cell: (i) => i.risk ? <div className={`it-risk2 tone-${BAND[bandOf(i)][1]}`}><span className="it-risk2-bar" aria-hidden="true"><span style={{ width: `${Math.round(i.risk.p_late * 100)}%` }} /></span>
        <b>{Math.round(i.risk.p_late * 100)}%</b><span className="it-risk2-l">{t(BAND[bandOf(i)][0])}</span></div>
        : <span className="na">{t("Not estimated")}</span> },
  ];
}

function itemNext(i: ItemRow, t: (k: string) => string): [string, string][] {
  const out: [string, string][] = [];
  if (i.date_needed) out.push(["bad", t("Add the date this item is needed on site, so its risk can be worked out.")]);
  if (i.submittal_state === "rejected") out.push(["bad", t("The supplier's documents do not meet the specification. Ask for a resubmittal.")]);
  if (bandOf(i) === "late") out.push(["warn", t("Likely to arrive late. Check the alternatives or ask the supplier to expedite.")]);
  if (bandOf(i) === "watch") out.push(["warn", t("Some risk of arriving late. Keep an eye on the journey.")]);
  if (!i.vendor) out.push(["info", t("No supplier chosen yet. Award the package first.")]);
  return out.length ? out : [["ok", t("On track. Nothing to do right now.")]];
}

function RowDetail({ i, trip, reload }: { i: ItemRow; trip?: Trip; reload: () => void }) {
  const { t } = useApp();
  const route = [i.origin_city, ...(i.route || []).filter((x) => x !== i.origin_city)].filter(Boolean).join(" → ");
  const facts: FactTile[] = [
    { icon: "users", hue: "violet", label: t("Supplier"), value: i.vendor || t("Not chosen yet"), who: i.vendor || undefined },
    { icon: "layers", hue: "iris", label: t("Category"), value: `${i.category || t("Not specified")}${i.rating_class ? ` · ${i.rating_class}` : ""}` },
    { icon: "clock", hue: "amber", label: t("Quoted lead time"), value: i.quoted_lead_time_weeks ? `${i.quoted_lead_time_weeks} ${t("weeks")}` : t("Not quoted") },
    { icon: "calendar", hue: "sky", label: t("Needed on site"), value: i.required_on_site ? niceDate(i.required_on_site) : t("Date missing") },
    { icon: "globe", hue: "teal", label: t("Route"), value: route || t("Not known yet") },
    { icon: "gauge", hue: "rose", label: t("Schedule float"), value: i.total_float_days != null ? `${i.total_float_days} ${t("days")}` : t("Not specified") },
  ];
  return (
    <div className="pk2-detail pk2-detail-x it-detail">
      <section className="pk2-sec"><h3>{t("Journey")}</h3>
        {trip?.stages.length ? <ol className="pk2-steps">{trip.stages.map(([label, ok]) => <li key={label} className={ok ? "on" : ""}><span><Icon name={ok ? "check" : "clock"} size={11} strokeWidth={2.6} /></span>{t(label)}</li>)}</ol>
          : <p className="na">{t("Dates not known yet")}</p>}</section>
      <section className="pk2-sec"><h3>{t("Key facts")}</h3>
        <FactTiles items={facts} /></section>
      <section className="pk2-sec"><h3>{t("Expected arrival")}</h3><EtaForm i={i} onDone={reload} /></section>
      <section className="pk2-sec"><h3>{t("What to do next")}</h3>
        <ul className="pk2-next">{itemNext(i, t).map(([tone, text]) => <li key={text} className={tone}><Icon name={NEXT_ICON[tone]} size={15} /><span>{text}</span></li>)}</ul></section>
      <footer className="pk2-actions">
        <Link className="btn sm" href={`/item/?id=${i.id}`}>{t("Open item")}<Icon name="arrowRight" size={13} /></Link></footer>
    </div>);
}

const NEXT_ICON: Record<string, IconName> = { bad: "xCircle", warn: "alert", info: "info", ok: "checkCircle" };

/** "in 210 days" / "12 days ago" for a date. */
function inDays(d: string | null | undefined, t: (k: string) => string): string {
  if (!d) return "";
  const n = Math.round((new Date(d).getTime() - Date.now()) / 864e5);
  return n === 0 ? t("today") : n > 0 ? `${t("in")} ${n} ${t(n === 1 ? "day" : "days")}` : `${-n} ${t(-n === 1 ? "day ago" : "days ago")}`;
}

export function ItemsView() {
  const { t, project, tick } = useApp();
  const [its, err, reload] = useLoad(() => api<ItemRow[]>(`/projects/${project?.id ?? ""}/items`), [project?.id, tick]);
  const [band] = useState<string | null>(() => (typeof window === "undefined" ? null : new URLSearchParams(location.search).get("risk")));
  const trips = useTrips(its);
  const cols = useColumns(trips);
  if (err) return <ErrorCard err={err} retry={reload} />;
  if (!its) return <Skeleton rows={1} height={320} />;
  return (
    <><ItemsHeader its={its} />
      <section className="x-card it-list" aria-label={t("All equipment")}>
        <header className="x-card-h"><h2>{t("All equipment")}</h2><span className="x-count">{its.length}</span></header>
        <DataTable key={band || "all"} rows={its} columns={cols} rowKey={(i) => i.id} searchText={(i) => `${i.code} ${i.name} ${i.vendor || ""}`} searchPlaceholder={t("Search item or supplier")}
          initialFacet={band || undefined} initialSort={{ key: "risk", dir: "desc" }} exportName="equipment" noun="items"
          facets={[{ key: "late", label: "Likely late", test: (i) => bandOf(i) === "late" }, { key: "watch", label: "At risk", test: (i) => bandOf(i) === "watch" },
            { key: "ok", label: "On track", test: (i) => bandOf(i) === "ok" }, { key: "none", label: "No estimate", test: (i) => bandOf(i) === "none" }]}
          expand={(i) => <RowDetail i={i} trip={trips[i.id]} reload={reload} />} />
      </section>
      <TrackerUpload onDone={reload} />
      <CriticalPathPanel projectId={project?.id ?? ""} tick={tick} /></>);
}
