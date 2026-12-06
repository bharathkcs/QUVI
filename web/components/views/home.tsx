"use client";
/** Home: one compact header, the headline numbers, the "can it be awarded today?" answers, then four equal cards.
 *  Every card shows at most HOME_ROWS rows; "View all" opens the page that lists every row (Needs attention,
 *  the equipment tracker, the audit log), so the page stays the same size however big the project gets. */
import dynamic from "next/dynamic";
import Link from "next/link";
import { api, beacon, errorText } from "@/lib/api";
import type { AlertRow, ItemRow, PackageRow, PendingDecision, RunsPage } from "@/lib/models";
import { useApp, useLoad } from "@/lib/app";
import type { PackageAnswer } from "@/lib/types";
import { agoWords, assistantName, plain, niceDate } from "@/lib/humanize";
import { Icon, IconName } from "../icons";
import { AnswerHero, HeroPackage, loadAnswers } from "../answerhero";
import { ErrorCard, Skeleton } from "../ui";
import { Badge, BadgeTone, KpiStrip, NoneRow, PageTitle, Section } from "../x";

const UploadOwn = dynamic(() => import("../demo").then((m) => m.UploadOwn), { ssr: false });

/** Rows per card on the home page. */
export const HOME_ROWS = 3;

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
      api<ItemRow[]>(`/projects/${pid}/items`), api<PackageRow[]>(`/projects/${pid}/packages`), api<RunsPage>(`/runs?project_id=${pid}&limit=20`).catch((): RunsPage => ({ items: [] }))]);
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
    <li className="x-row">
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

function NeedsYou({ needs, reload }: { needs: NeedRow[]; reload: () => void }) {
  const { t } = useApp();
  return (
    <Section id="w-needs-you" title={t("Needs you")} total={needs.length} href="/attention/#needs">
      {needs.length ? <ul className="x-rows">{needs.slice(0, HOME_ROWS).map((r) => <NeedLine key={r.key} r={r} reload={reload} />)}</ul>
        : <NoneRow text={t("You're all caught up. New decisions and alerts will show up here.")} />}
    </Section>);
}

function HealthCheck({ checks }: { checks: Check[] }) {
  const { t } = useApp();
  const problems = checks.filter((c) => c.tone !== "ok").length;
  return (
    <Section id="w-health" title={t("Project health check")} total={checks.length} href="/attention/#health"
      extra={<Badge tone={problems ? "attn" : "ok"}>{problems ? `${problems} ${t("to look at")}` : t("All good")}</Badge>}>
      <ul className="x-rows">{checks.slice(0, HOME_ROWS).map((c) => <CheckLine key={c.key} c={c} />)}</ul>
    </Section>);
}

function RiskCard({ its }: { its: ItemRow[] }) {
  const { t } = useApp();
  const ranked = its.flatMap((i) => (i.risk ? [{ ...i, p: i.risk.p_late }] : [])).sort((a, b) => b.p - a.p);
  return (
    <Section id="w-risk" title={t("Equipment most likely to be late")} total={ranked.length} href="/items/" viewLabel={`${t("Open the equipment tracker")} (${its.length})`}>
      {ranked.length ? <table className="x-table">
        <thead><tr><th>{t("Item")}</th><th>{t("Needed on site")}</th><th className="num">{t("Chance late")}</th></tr></thead>
        <tbody>{ranked.slice(0, HOME_ROWS).map((i) => (
          <tr key={i.id}>
            <td><Link href={`/item/?id=${i.id}`} className="strong">{i.code}</Link><div className="x-row-meta ellipsis">{i.name}</div></td>
            <td className="nowrap">{i.date_needed ? <Badge tone="attn">{t("Date missing")}</Badge> : niceDate(i.required_on_site)}</td>
            <td className="num"><span className="x-pct"><span className="x-pct-bar"><span style={{ width: `${Math.round(i.p * 100)}%` }} /></span><b>{Math.round(i.p * 100)}%</b></span></td>
          </tr>))}</tbody></table>
        : <NoneRow text={t("No delivery estimates yet. They appear once an item has a supplier and a required-on-site date.")} />}
    </Section>);
}

const RUN_TONE: Record<string, [BadgeTone, string]> = { ok: ["ok", "Finished"], needs_human: ["attn", "Needs a person"], failed: ["crit", "Failed"] };

function RecentUpdates({ runs }: { runs: RunsPage["items"] }) {
  const { t } = useApp();
  return (
    <Section id="w-recent" title={t("Recent updates")} total={runs.length} href="/governance/?tab=audit" viewLabel={t("Open the full audit log")}>
      {runs.length ? <ul className="x-rows">{runs.slice(0, HOME_ROWS).map((r) => { const [tone, label] = RUN_TONE[r.status] || ["neutral", "In progress"]; return (
        <li key={r.id} className="x-row">
          <span className="x-ic"><Icon name="history" size={16} /></span>
          <div className="x-row-t"><div className="x-row-title"><span className="ellipsis">{plain(r.summary)}</span></div>
            <div className="x-row-meta">{assistantName(r.agent)} · {agoWords(r.started_at)}</div></div>
          <Badge tone={tone}>{t(label)}</Badge>
        </li>); })}</ul>
        : <NoneRow text={t("No updates yet.")} />}
    </Section>);
}

function HomeKpis({ d, groups }: { d: HomeData; groups: AlertGroup[] }) {
  const { t } = useApp();
  const late = d.its.filter((i) => riskBand(i) === "late").length;
  const ready = d.pks.filter((p) => p.status === "awaiting_award").length;
  return <KpiStrip label={t("Project at a glance")} items={[
    { label: t("Packages"), value: d.pks.length, hint: t("things you are buying"), href: "/packages/" },
    { label: t("Ready to award"), value: ready, hint: t("waiting for your decision"), href: "/packages/?stage=ready", strong: ready > 0 },
    { label: t("Equipment tracked"), value: d.its.length, hint: t("long-lead items"), href: "/items/" },
    { label: t("Likely late"), value: late, hint: t("60%+ chance of arriving late"), href: "/items/?risk=late", strong: late > 0 },
    { label: t("Open alerts"), value: groups.length, hint: t("route disruptions"), href: "/alerts/", strong: groups.length > 0 },
  ]} />;
}

export function HomeView() {
  const { t, project, locale } = useApp();
  const [d, err, reload] = useHomeData();
  if (err) return <ErrorCard err={err} retry={reload} />;
  if (!d) return <Skeleton rows={2} height={180} />;
  const groups = groupAlerts(d.al.filter((a) => a.status === "open"));
  const needs = buildNeeds(d, groups, t);
  const checks = buildChecks(d.its, groups, t);
  const today = new Date().toLocaleDateString(locale, { weekday: "long", day: "numeric", month: "long" });
  return (
    <>
      <PageTitle title={t("Home")} sub={`${today} · ${project?.name ?? ""}`}
        actions={<Link className="btn" href="/packages/?new=1"><Icon name="plus" size={15} />{t("New package")}</Link>} />
      <HomeKpis d={d} groups={groups} />
      <AnswerHero answers={d.answers} />
      <div className="x-grid2">
        <NeedsYou needs={needs} reload={reload} />
        <HealthCheck checks={checks} />
        <RiskCard its={d.its} />
        <RecentUpdates runs={d.runs.items || []} />
      </div>
      <UploadOwn projectId={project?.id ?? ""} />
    </>
  );
}
