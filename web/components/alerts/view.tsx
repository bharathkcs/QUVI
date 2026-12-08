"use client";
/** Alerts: disruptions on your delivery routes, from the route watch and from your own team. A compact figure strip,
 *  the route watch corridor table, one row of filters, the alert table (details open inline), the world events behind
 *  them, and "create an alert / try a what-if". */
import { useMemo, useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import { humanize } from "@/lib/humanize";
import type { AlertRow, ItemRow, WorldEvent } from "@/lib/models";
import { Icon } from "../icons";
import { Column, DataTable, Hi, SearchField, Seg } from "../table";
import { Chip, Empty, ErrorCard, PageHead, Skeleton } from "../ui";
import { KpiStrip, LineTabs } from "../x";
import { Act, AlertDetail, useAlertColumns } from "./card";
import { CreateAlertDialog } from "./create";
import { AlertsData, CustomAlert, headline, ScenarioKind, SEV_LABEL, sevBand, ShownAlert } from "./model";
import { RouteWatch } from "./routes";

type View = "alerts" | "events";
type StatusF = "open" | "done" | "all";
type SevF = "all" | "critical" | "high" | "medium" | "low";
type SourceF = "all" | "feed" | "team";

async function loadAlerts(pid: string): Promise<AlertsData> {
  const [al, custom, events, items] = await Promise.all([api<AlertRow[]>(`/alerts?project_id=${pid}`),
    api<CustomAlert[]>(`/projects/${pid}/alerts/custom`).catch((): CustomAlert[] => []),
    api<WorldEvent[]>(`/watch/events?project_id=${pid}`), api<ItemRow[]>(`/projects/${pid}/items`).catch((): ItemRow[] => [])]);
  const byId = new Map(custom.map((c) => [c.id, c]));
  const alerts: ShownAlert[] = al.map((a) => ({ ...a, custom: byId.has(a.id), scenario: byId.get(a.id)?.scenario ?? null }));
  return { alerts, events, items, itemId: Object.fromEntries(items.map((i) => [i.code, i.id])) };
}

function AlertStats({ al }: { al: ShownAlert[] }) {
  const { t } = useApp();
  const open = al.filter((a) => a.status === "open");
  const critical = open.filter((a) => a.severity >= 8).length;
  const affected = new Set(open.flatMap((a) => a.affected_items || [])).size;
  const team = al.filter((a) => a.custom).length;
  return (
    <div className="al-kpis">
      <KpiStrip label={t("Alerts at a glance")} items={[
        { label: t("Need action"), value: open.length, hint: t("open alerts"), strong: open.length > 0 },
        { label: t("Critical"), value: critical, hint: t("severity 8 and above"), strong: critical > 0 },
        { label: t("Equipment affected"), value: affected, hint: t("on a disrupted route") },
        { label: t("From your team"), value: team, hint: t("alerts and what-ifs") },
      ]} />
    </div>);
}

interface Filters { q: string; status: StatusF; sev: SevF; source: SourceF; item: string }

function applyFilters(al: ShownAlert[], f: Filters): ShownAlert[] {
  const q = f.q.trim().toLowerCase();
  return al.filter((a) => (f.status === "all" || (f.status === "open") === (a.status === "open"))
    && (f.sev === "all" || sevBand(a.severity) === f.sev)
    && (f.source === "all" || (f.source === "team") === a.custom)
    && (!f.item || (a.affected_items || []).includes(f.item))
    && (!q || `${a.message} ${headline(a)} ${a.scenario?.location || a.event?.location || ""} ${(a.affected_items || []).join(" ")}`.toLowerCase().includes(q)))
    .sort((a, b) => Number(b.status === "open") - Number(a.status === "open") || b.severity - a.severity || b.created_at.localeCompare(a.created_at));
}

/** Every filter on one line: search, status, severity, source and equipment, all the same height. */
function FilterBar({ f, set, items }: { f: Filters; set: (p: Partial<Filters>) => void; items: ItemRow[] }) {
  const { t } = useApp();
  return (
    <div className="toolbar al-filters" role="search" aria-label={t("Filter alerts")}>
      <SearchField value={f.q} onChange={(q) => set({ q })} placeholder={t("Search alerts, places or equipment")} />
      <Seg label={t("Status")} value={f.status} onChange={(status) => set({ status })}
        items={[{ key: "open", label: t("Needs action") }, { key: "done", label: t("Handled") }, { key: "all", label: t("All") }]} />
      <select value={f.sev} onChange={(e) => set({ sev: e.target.value as SevF })} aria-label={t("Severity")}>
        <option value="all">{t("Any severity")}</option>{(["critical", "high", "medium", "low"] as const).map((k) => <option key={k} value={k}>{t(SEV_LABEL[k])}</option>)}</select>
      <select value={f.source} onChange={(e) => set({ source: e.target.value as SourceF })} aria-label={t("Source")}>
        <option value="all">{t("All sources")}</option><option value="feed">{t("Route watch")}</option><option value="team">{t("Your team")}</option></select>
      <select className="al-eq" value={f.item} onChange={(e) => set({ item: e.target.value })} aria-label={t("Equipment")}>
        <option value="">{t("All equipment")}</option>{items.map((i) => <option key={i.id} value={i.code}>{i.code} · {i.name}</option>)}</select>
    </div>);
}

function AlertList({ d, act, onCreate }: { d: AlertsData; act: Act; onCreate: (k: ScenarioKind) => void }) {
  const { t } = useApp();
  const [f, setF] = useState<Filters>({ q: "", status: "open", sev: "all", source: "all", item: "" });
  const rows = useMemo(() => applyFilters(d.alerts, f), [d.alerts, f]);
  const columns = useAlertColumns(d.itemId, act, f.q);
  const filtered = f.q.trim() !== "" || f.status !== "open" || f.sev !== "all" || f.source !== "all" || f.item !== "";
  return (
    <>
      <AlertStats al={d.alerts} />
      <RouteWatch alerts={d.alerts} events={d.events} items={d.items} itemId={d.itemId} />
      <section className="x-card al-box" aria-label={t("Your alerts")}>
        <FilterBar f={f} set={(p) => setF({ ...f, ...p })} items={d.items} />
        <DataTable rows={rows} columns={columns} rowKey={(a) => a.id} noun="alerts" expand={(a) => <AlertDetail a={a} />}
          empty={<Empty icon="checkCircle" tone="ok" title={t(!filtered ? "Nothing needs action." : "No alerts match these filters.")}
            hint={filtered ? undefined : t("Your delivery routes look clear. Heard about something the feeds missed? Add it yourself.")}
            action={filtered ? <button className="ghost sm" onClick={() => setF({ q: "", status: "open", sev: "all", source: "all", item: "" })}>{t("Clear filters")}</button>
              : <button className="ghost" onClick={() => onCreate("alert")}><Icon name="plus" size={15} />{t("Create an alert")}</button>} />} />
      </section>
    </>);
}

function useEventColumns(): Column<WorldEvent>[] {
  const { t } = useApp();
  return [
    { key: "loc", header: t("Place"), sort: (e) => e.location, filter: (e) => e.location, cell: (e, q) => <b className="strong"><Hi text={e.location} q={q} /></b> },
    { key: "cat", header: t("What is happening"), sort: (e) => e.category, filter: (e) => humanize(e.category), cell: (e, q) => <Hi text={humanize(e.category)} q={q} /> },
    { key: "sev", header: t("How serious"), sort: (e) => e.severity_final, cell: (e) => <span className={`al-tag ${sevBand(e.severity_final)}`}>{e.severity_final}/10 · {t(SEV_LABEL[sevBand(e.severity_final)])}</span> },
    { key: "src", header: t("Reports"), align: "right", sort: (e) => e.sources_count,
      tip: t("Number of independent news or shipping sources reporting it. Single-source events are capped at a lower severity."),
      cell: (e) => <span className="nowrap">{e.sources_count}{e.capped_single_source && <span className="small muted"> · {t("unconfirmed")}</span>}</span> },
    { key: "st", header: t("Status"), sort: (e) => e.status, filter: (e) => humanize(e.status), cell: (e) => <Chip label={humanize(e.status)} cls={e.status === "active" ? "warn" : "grey"} /> },
  ];
}

function EventsTable({ evs }: { evs: WorldEvent[] }) {
  const { t } = useApp();
  return (
    <div className="card flush">
      <DataTable rows={evs} columns={useEventColumns()} rowKey={(e) => e.id} searchText={(e) => `${e.location} ${humanize(e.category)} ${e.status}`} noun="events"
        searchPlaceholder={t("Search places or events")} initialSort={{ key: "sev", dir: "desc" }} exportName="world-events"
        empty={<Empty icon="globe" tone="info" title={t("No world events recorded yet.")} hint={t("Use “Check routes now” to look for disruptions.")} />} />
    </div>);
}

/** The same tab bar as an equipment item (Overview, Journey, …), so the two pages feel alike (owner review 2026-12-08). */
function ViewTabs({ view, setView, d }: { view: View; setView: (v: View) => void; d?: AlertsData }) {
  const { t } = useApp();
  const open = (d?.alerts || []).filter((a) => a.status === "open").length;
  return <LineTabs label={t("Alert sections")} idPrefix="atab" cur={view} onPick={(k) => setView(k as View)}
    tabs={[{ key: "alerts", label: t("Your alerts"), icon: "bell", count: d ? open : undefined, alert: open > 0 },
      { key: "events", label: t("World event watch"), icon: "globe", count: d?.events.length }]} />;
}

export function AlertsView() {
  const { t, project, toast, tick } = useApp();
  const [view, setView] = useState<View>("alerts");
  const [creating, setCreating] = useState<ScenarioKind | null>(null);
  const [d, err, reload] = useLoad(() => loadAlerts(project?.id ?? ""), [project?.id, tick]);
  const act: Act = async (fn, done) => { try { await fn(); if (done) toast(done, "ok"); reload(); } catch (e) { toast(errorText(e), "bad"); } };
  if (err) return <ErrorCard err={err} retry={reload} />;
  return (
    <>
      <PageHead icon="alert" title={t("Alerts")}
        sub={t("Disruptions on your delivery routes, such as port closures, storms or strikes, that could delay your equipment. Most serious first.")}
        actions={<>
          <button className="ghost" id="poll" title={t("Look for new disruptions on every route now")}
            onClick={() => act(() => api(`/watch/poll?project_id=${project?.id ?? ""}`, { method: "POST" }), t("Routes checked."))}><Icon name="refresh" size={15} />{t("Check routes now")}</button>
          <button className="ghost" id="new-whatif" onClick={() => setCreating("what_if")}><Icon name="sliders" size={15} />{t("Try a what-if")}</button>
          <button id="new-alert" onClick={() => setCreating("alert")}><Icon name="plus" size={15} />{t("Create alert")}</button></>} />
      <ViewTabs view={view} setView={setView} d={d} />
      <div role="tabpanel" id={`atabpanel-${view}`} aria-labelledby={`atab-${view}`} className="x-tabpanel al-panel">
        {!d ? <Skeleton rows={2} height={140} /> : view === "alerts" ? <AlertList d={d} act={act} onCreate={setCreating} /> : <EventsTable evs={d.events} />}</div>
      {creating && d && <CreateAlertDialog items={d.items} kind={creating} onClose={() => setCreating(null)}
        onCreated={(a) => { setCreating(null); setView("alerts"); toast(t(a.scenario?.kind === "what_if" ? "What-if added. Its impact is shown on the card." : "Alert created."), "ok"); reload(); }} />}
    </>);
}
