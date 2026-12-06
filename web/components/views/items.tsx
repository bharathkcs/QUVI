"use client";
/** The equipment tracker (list) and one item's page. The item page is a set of sub-tabs, so nothing is crammed into one
 *  long scroll: Overview, Journey, Schedule & risk, Supplier documents, Alternatives and History. A link such as
 *  /item/?id=…#documents opens that tab. */
import Link from "next/link";
import { ReactNode, useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import { useHash } from "@/lib/hooks";
import type { PassportEvent } from "@/lib/models";
import { useAssistant } from "../assistant";
import { announceTab } from "../assistant/page-tab";
import { Icon, IconName } from "../icons";
import { ErrorCard, PageHead, RiskChip, Skeleton } from "../ui";
import { DocumentsTab } from "../items/documents";
import { Journey } from "../items/journey";
import { ItemFull, modeOf, MODE_ICON, riskOf, stagesOf, stopsOf } from "../items/model";
import { AlternativesTab, HistoryTab } from "../items/more";
import { OverviewTab } from "../items/overview";
import { RequiredDateForm, ScheduleTab } from "../items/schedule";
import { DetailScope, LineTabs } from "../x";

export { ItemsView } from "../items/list";

type TabKey = "overview" | "journey" | "schedule" | "documents" | "alternatives" | "history";
interface TabDef { key: TabKey; label: string; icon: IconName; count?: number; alert?: boolean }

function ItemHead({ it }: { it: ItemFull }) {
  const { t, feature } = useApp();
  const { ask } = useAssistant();
  const rk = riskOf(it), mode = modeOf(it);
  return (
    <PageHead crumbs={[{ href: "/items/", label: t("Equipment tracker") }]} icon={MODE_ICON[mode]}
      title={<>{it.code} <span className="title-soft">{it.name}</span></>}
      status={rk ? <RiskChip p={rk.p_late} /> : undefined}
      sub={<>{it.vendor || t("Supplier not chosen yet")}{it.category ? ` · ${it.category}` : ""}{it.rating_class ? ` · ${it.rating_class}` : ""}</>}
      actions={feature("ask_why") ? <button className="ghost" onClick={() => ask(`What is the delivery risk for ${it.code}?`)}>
        <Icon name="sparkles" size={15} />{t("Ask about this item")}</button> : undefined} />);
}

function AlertNotices({ it }: { it: ItemFull }) {
  const { t } = useApp();
  return <>{it.alerts.filter((a) => a.status !== "handled").map((a) => (
    <div key={a.id} className={`notice it-alert ${a.severity >= 8 ? "bad" : "warn"}`}><span className={`sev ${a.severity >= 8 ? "hi" : ""}`}>{a.severity}</span>
      <span><b>{t("Route alert")}:</b> {String(a.message).replace(/^Severity \d+:\s*/, "")}</span><Link href="/alerts/" className="more">{t("Open")}</Link></div>))}</>;
}

const KEYS: TabKey[] = ["overview", "journey", "schedule", "documents", "alternatives", "history"];

function useTab(): [TabKey, (k: TabKey) => void] {
  const hash = useHash();
  const [picked, setPicked] = useState<TabKey | null>(null);
  const cur = picked ?? (KEYS.includes(hash as TabKey) ? (hash as TabKey) : "overview");
  const set = (k: TabKey) => { setPicked(k); history.replaceState(null, "", `${location.pathname}${location.search}#${k}`); };
  return [cur, set];
}

function tabsFor(it: ItemFull, pp: PassportEvent[]): TabDef[] {
  const issues = it.submittal ? it.submittal.result.checks.filter((c) => c.verdict !== "COMPLIES").length : 0;
  const alts = it.alternatives?.result.alternatives.length ?? 0;
  return [
    { key: "overview", label: "Overview", icon: "gauge" },
    { key: "journey", label: "Journey", icon: MODE_ICON[modeOf(it)], count: it.alerts.filter((a) => a.status !== "handled").length, alert: true },
    { key: "schedule", label: "Schedule & risk", icon: "calendar" },
    { key: "documents", label: "Supplier documents", icon: "file", count: issues, alert: true },
    { key: "alternatives", label: "Alternatives", icon: "layers", count: alts },
    { key: "history", label: "History", icon: "history", count: pp.length },
  ];
}

function ItemBody({ it, pp, reload }: { it: ItemFull; pp: PassportEvent[]; reload: () => void }) {
  const { t, tick } = useApp();
  const [cur, set] = useTab();
  useEffect(() => { announceTab(cur); }, [cur]);
  const rk = riskOf(it), mode = modeOf(it);
  const stops = useMemo(() => stopsOf(it, t("Site")), [it, t]);
  const stages = useMemo(() => stagesOf(it, rk, mode), [it, rk, mode]);
  const body: Record<TabKey, () => ReactNode> = {
    overview: () => <OverviewTab it={it} rk={rk} mode={mode} stops={stops} stages={stages} go={(k) => set(k as TabKey)} />,
    journey: () => <Journey stops={stops} stages={stages} mode={mode} />,
    schedule: () => <ScheduleTab it={it} rk={rk} />,
    documents: () => <DocumentsTab it={it} reload={reload} tick={tick} />,
    alternatives: () => <AlternativesTab it={it} rk={rk} />,
    history: () => <HistoryTab pp={pp} />,
  };
  return (
    <>
      <LineTabs label={t("Item sections")} idPrefix="itab" cur={cur} onPick={(k) => set(k as TabKey)} tabs={tabsFor(it, pp).map((x) => ({ ...x, label: t(x.label) }))} />
      <div role="tabpanel" id={`itabpanel-${cur}`} aria-labelledby={`itab-${cur}`} className="it-panel x-tabpanel" key={cur}><DetailScope>{body[cur]()}</DetailScope></div>
    </>);
}

export function ItemView({ id }: { id: string }) {
  const { tick } = useApp();
  const { setSubject } = useAssistant();
  const [d, err, reload] = useLoad(async () => {
    const [it, pp] = await Promise.all([api<ItemFull>(`/items/${id}`), api<PassportEvent[]>(`/items/${id}/passport`)]); return { it, pp };
  }, [id, tick]);
  useEffect(() => { if (d?.it) setSubject(d.it.code, { title: d.it.name, vendors: d.it.vendor ? [d.it.vendor] : [] }); }, [d?.it, setSubject]);
  if (err) return <ErrorCard err={err} retry={reload} />;
  if (!d) return <Skeleton rows={2} height={220} />;
  return (
    <>
      <ItemHead it={d.it} />
      {d.it.date_needed && <RequiredDateForm id={id} reload={reload} />}
      <AlertNotices it={d.it} />
      <ItemBody it={d.it} pp={d.pp} reload={reload} />
    </>);
}
