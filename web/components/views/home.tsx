"use client";
/** Home: only the essentials. A short greeting, four headline numbers, the "can it be awarded today?" answers, what needs
 *  you, the delivery risk of the equipment, and the upload panel. List cards show at most HOME_ROWS rows plus "View all". */
import dynamic from "next/dynamic";
import { api } from "@/lib/api";
import type { AlertRow, ItemRow, PackageRow, PendingDecision, RunsPage } from "@/lib/models";
import { useApp, useLoad } from "@/lib/app";
import type { PackageAnswer } from "@/lib/types";
import type { IconName } from "../icons";
import { AnswerHero, HeroPackage, loadAnswers } from "../answerhero";
import { CheckLine, NeedLine, NeedsYou, useDecide } from "../home/feeds";
import { HomeHero } from "../home/hero";
import { HOME_ROWS, riskMix } from "../home/insights";
import { RiskCard } from "../home/visuals";
import { ErrorCard, Skeleton } from "../ui";
import type { BadgeTone } from "../x";
import { FirstSteps } from "../home/first-steps";

const UploadOwn = dynamic(() => import("../demo").then((m) => m.UploadOwn), { ssr: false });

/** Kept here for the pages that import them from the home view. */
export { CheckLine, HOME_ROWS, NeedLine, useDecide };

/** Items by delivery-risk band: likely late (60%+), at risk (30–60%), on track, or no estimate yet. */
export const riskBand = (i: { risk?: { p_late: number } | null }): "late" | "watch" | "ok" | "none" =>
  !i.risk ? "none" : i.risk.p_late >= 0.6 ? "late" : i.risk.p_late >= 0.3 ? "watch" : "ok";

export interface AlertGroup { key: string; message: string; severity: number; items: string[]; n: number }

/** Identical alerts (the same event sent more than once) are shown once, with a count. */
export function groupAlerts(open: AlertRow[]): AlertGroup[] {
  const m = new Map<string, AlertGroup>();
  for (const a of open) {
    const key = a.event?.group_id || a.message;
    const g = m.get(key);
    if (g) m.set(key, { ...g, n: g.n + 1, items: Array.from(new Set([...g.items, ...(a.affected_items ?? [])])) });
    else m.set(key, { key, message: String(a.message).replace(/^Severity \d+:\s*/, ""), severity: a.severity, items: [...(a.affected_items ?? [])], n: 1 });
  }
  return Array.from(m.values()).sort((x, y) => y.severity - x.severity);
}

export interface Check { key: string; tone: "ok" | "warn" | "bad"; title: string; sub: string; href: string; cta: string }

export interface HomeData { answers: PackageAnswer[]; dec: PendingDecision[]; al: AlertRow[]; its: ItemRow[]; pks: PackageRow[]; runs: RunsPage }
type Tr = (k: string) => string;

export function useHomeData() {
  const { project, feature, tick } = useApp();
  return useLoad(async () => {
    const pid = project?.id ?? "";
    const [dec, al, its, pks, runs] = await Promise.all([api<PendingDecision[]>(`/decisions/pending?project_id=${pid}`), feature("global_watch") ? api<AlertRow[]>(`/alerts?project_id=${pid}`) : Promise.resolve<AlertRow[]>([]),
      feature("items") ? api<ItemRow[]>(`/projects/${pid}/items`) : Promise.resolve<ItemRow[]>([]),
      feature("packages") ? api<PackageRow[]>(`/projects/${pid}/packages`) : Promise.resolve<PackageRow[]>([]), api<RunsPage>(`/runs?project_id=${pid}&limit=20`).catch((): RunsPage => ({ items: [] }))]);
    const answers = await loadAnswers(pks as HeroPackage[]);
    return { answers, dec, al, its, pks, runs } as HomeData;
  }, [project?.id, tick]);
}

/** The project health rows: late equipment, route disruptions, supplier documents and missing dates. Problems first. */
export function buildChecks(its: ItemRow[], groups: AlertGroup[], t: Tr): Check[] {
  const late = its.filter((i) => riskBand(i) === "late");
  const watch = its.filter((i) => riskBand(i) === "watch");
  const noDate = its.filter((i) => i.date_needed);
  const docsBad = its.filter((i) => ["rejected", "REVISE_AND_RESUBMIT", "revise_and_resubmit"].includes(String(i.submittal_state)));
  const all: Check[] = [
    late.length ? { key: "late", tone: "bad", title: `${late.length} ${t(late.length === 1 ? "item is likely to arrive late" : "items are likely to arrive late")}`,
      sub: `${late.map((i) => i.code).join(", ")}${watch.length ? ` · ${watch.length} ${t("more at risk")}` : ""}`, href: "/items/?risk=late", cta: "See why" }
      : { key: "late", tone: "ok", title: t("All equipment on track"), sub: t("No item is likely to arrive after its required-on-site date."), href: "/items/", cta: "View" },
    groups.length ? { key: "alerts", tone: groups[0].severity >= 8 ? "bad" : "warn", title: `${groups.length} ${t(groups.length === 1 ? "route disruption to check" : "route disruptions to check")}`,
      sub: `${t("Most serious")}: ${groups[0].message.split(".")[0]}`, href: "/alerts/", cta: "Open" }
      : { key: "alerts", tone: "ok", title: t("Delivery routes are clear"), sub: t("No open disruptions on your routes."), href: "/alerts/", cta: "View" },
    docsBad.length ? { key: "docs", tone: "warn", title: `${docsBad.length} ${t(docsBad.length === 1 ? "supplier document needs fixing" : "supplier documents need fixing")}`,
      sub: t("They do not meet your specification yet."), href: `/item/?id=${docsBad[0].id}#documents`, cta: "Review" }
      : { key: "docs", tone: "ok", title: t("Supplier documents are in order"), sub: t("No document is waiting to be fixed."), href: "/items/", cta: "View" },
    ...(noDate.length ? [{ key: "dates", tone: "warn" as const, title: `${noDate.length} ${t(noDate.length === 1 ? "item has no required-on-site date" : "items have no required-on-site date")}`,
      sub: t("Without a date, the app cannot tell if it will be late."), href: `/item/?id=${noDate[0].id}`, cta: "Add date" }] : []),
  ];
  const rank = { bad: 0, warn: 1, ok: 2 } as const;
  return [...all].sort((a, b) => rank[a.tone] - rank[b.tone]);
}

/** One "needs you" row: a decision to make or a route disruption to check. */
export interface NeedRow { key: string; icon: IconName; title: string; meta: string; tone: BadgeTone; badge: string; href?: string; decision?: PendingDecision }

export function buildNeeds(d: HomeData, groups: AlertGroup[], t: Tr): NeedRow[] {
  const pk = Object.fromEntries(d.pks.map((p) => [p.code, p]));
  const decisions: NeedRow[] = d.dec.map((x) => x.type === "award"
    ? { key: x.id, icon: "scale", tone: "attn", badge: t("Decision"), title: `${t("Choose the supplier for")} ${x.subject.package_code}`,
      meta: `${t("Recommended")}: ${x.subject.recommended}${pk[x.subject.package_code] ? ` · ${pk[x.subject.package_code].title}` : ""}`,
      href: pk[x.subject.package_code] ? `/package/?id=${pk[x.subject.package_code].id}` : "/packages/" }
    : { key: x.id, icon: "mail", tone: "attn", badge: t("Decision"), title: t("Is this email a bid?"), meta: x.subject.summary || "", decision: x });
  const alerts: NeedRow[] = groups.map((g) => ({ key: g.key, icon: "alert", tone: g.severity >= 8 ? "crit" : "attn", badge: g.severity >= 8 ? t("Critical") : t("Route alert"),
    title: g.message.split(".")[0], meta: `${t("Severity")} ${g.severity}/10 · ${t("Affects")} ${g.items.join(", ") || t("no items")}${g.n > 1 ? ` · ${t("reported")} ${g.n}×` : ""}`, href: "/alerts/" }));
  return [...decisions, ...alerts];
}

export function HomeView() {
  const { t, project, feature } = useApp();
  const [d, err, reload] = useHomeData();
  if (err) return <ErrorCard err={err} retry={reload} />;
  if (!d) return <Skeleton rows={2} height={180} />;
  const groups = groupAlerts(d.al.filter((a) => a.status === "open"));
  const needs = buildNeeds(d, groups, t);
  const mix = riskMix(d.its);
  return (
    <div className="hm">
      <HomeHero needs={needs.length} stats={{ packages: d.pks.length, ready: d.pks.filter((p) => p.status === "awaiting_award").length, late: mix.late, items: d.its.length,
        alerts: groups.length, critical: groups.filter((g) => g.severity >= 8).length }} />
      {feature("packages") && <FirstSteps pks={d.pks} />}
      {feature("packages") && <AnswerHero answers={d.answers} />}
      <div className={feature("items") ? "hm-two" : undefined}>
        <NeedsYou needs={needs} reload={reload} />
        {feature("items") && <RiskCard its={d.its} mix={mix} />}
      </div>
      {feature("supplier_check") && <UploadOwn projectId={project?.id ?? ""} />}
    </div>
  );
}
