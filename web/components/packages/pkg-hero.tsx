"use client";
/** The package page header, like a profile: who/what it is, where it stands, and its key numbers as coloured tiles. */
import { inr } from "@/lib/api";
import { useApp } from "@/lib/app";
import { humanize, niceDate, packageStage } from "@/lib/humanize";
import type { BidsResponse, Clarification, LevelingEnvelope, PackageRow, PendingDecision, VendorRow } from "@/lib/models";
import type { PackageAnswer } from "@/lib/types";
import { ReadinessChip } from "../answerhero";
import { useAssistant } from "../assistant";
import { Icon } from "../icons";
import { Badge, KpiStrip, PageTitle, toneOf } from "../x";
import { deadlineInfo, flagCount, isOpenStage, lowestOf, stageSteps } from "./pkg-data";
import { DeadlineChip, StageTrack } from "./pkg-ui";

export interface PackageData {
  p: PackageRow; bids: BidsResponse; vendors: VendorRow[]; clar: Clarification[]; dec: PendingDecision[]; lev: LevelingEnvelope | null; answer: PackageAnswer | null;
}

export const packageSteps = (d: PackageData): [string, boolean][] =>
  stageSteps(d.p.status, d.bids.bids.length, d.vendors.some((v) => v.label !== "NOT_CHECKED"), !!d.lev);

function deadlineHint(d: PackageData, t: (k: string) => string): string {
  const { days } = deadlineInfo(d.p.deadline);
  if (!d.p.deadline || days == null) return t("No deadline set");
  return `${niceDate(d.p.deadline)}${isOpenStage(d.p.status) && days >= 0 ? ` · ${days} ${t(days === 1 ? "day left" : "days left")}` : ""}`;
}

function HeroStats({ d }: { d: PackageData }) {
  const { t } = useApp();
  const low = lowestOf(d.lev);
  const flags = flagCount(d.vendors);
  const invited = Math.max(d.bids.tracker.length, d.bids.bids.length);
  const rec = d.p.awarded_vendor || d.lev?.result.recommended?.vendor;
  return <KpiStrip label={t("Package at a glance")} items={[
    { label: t("Bids received"), value: <>{d.bids.bids.length}{invited ? <small> / {invited}</small> : null}</>,
      hint: d.bids.not_yet_submitted.length ? `${d.bids.not_yet_submitted.length} ${t("still awaited")}` : t("every invited supplier has bid") },
    { label: t("Lowest true price"), value: low ? inr(low.leveled_total) : t("Not yet"), hint: low ? low.vendor : t("shown once bids are compared") },
    { label: t(d.p.awarded_vendor ? "Awarded to" : "Recommended"), value: <span className="x-kpi-word">{rec || t("Not decided yet")}</span>,
      hint: d.answer ? `${d.answer.comparable_vendors ?? 0} ${t("comparable bids")}` : undefined },
    { label: t("Supplier checks"), value: flags ? `${flags} ${t("to review")}` : d.vendors.length ? t("All clear") : t("Not run yet"), strong: flags > 0,
      hint: d.vendors.length ? `${d.vendors.length - flags} ${t("of")} ${d.vendors.length} ${t("verified")}` : undefined },
    { label: t("Bid deadline"), value: <span className="x-kpi-word">{d.p.deadline ? niceDate(d.p.deadline) : t("Not set")}</span>, hint: deadlineHint(d, t) },
  ]} />;
}

export function PackageHero({ d }: { d: PackageData }) {
  const { t, feature } = useApp();
  const { ask } = useAssistant();
  const { p } = d;
  const stage = packageStage(p.status);
  return (
    <header className="pk-hero">
      <PageTitle crumbs={[{ href: "/packages/", label: t("Packages & bids") }]}
        title={<>{p.code} <span className="title-soft">{p.title}</span></>}
        sub={<span className="pk-hero-meta">
          {d.answer && !p.awarded_vendor ? <ReadinessChip status={d.answer.award_readiness} /> : <Badge tone={toneOf(stage.tone)}>{t(stage.label)}</Badge>}
          <span>{humanize(p.category)}</span><span>{t("Reference")} <b className="mono">{p.rfq_ref}</b></span>
          {isOpenStage(p.status) && <DeadlineChip deadline={p.deadline} open />}
          {p.opened_early_by && <b>{t("Opened early by")} {p.opened_early_by}</b>}</span>}
        actions={feature("ask_why") ? <button className="ghost" onClick={() => ask(`Summarise the bids for ${p.code}`)}><Icon name="sparkles" size={15} />{t("Ask about this package")}</button> : undefined} />
      <HeroStats d={d} />
      <StageTrack steps={packageSteps(d)} />
    </header>);
}
