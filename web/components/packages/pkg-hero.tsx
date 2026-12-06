"use client";
/** The package page header: one card with what it is, its five key numbers and its progress through the stages. */
import Link from "next/link";
import { inr } from "@/lib/api";
import { useApp } from "@/lib/app";
import { humanize, niceDate, packageStage } from "@/lib/humanize";
import type { BidsResponse, Clarification, LevelingEnvelope, PackageRow, PendingDecision, VendorRow } from "@/lib/models";
import type { PackageAnswer } from "@/lib/types";
import { ReadinessChip } from "../answerhero";
import { useAssistant } from "../assistant";
import { Icon, IconName } from "../icons";
import { Badge, toneOf } from "../x";
import { deadlineInfo, flagCount, isOpenStage, lowestOf, stageSteps } from "./pkg-data";
import { CategoryTile, DeadlineChip } from "./pkg-ui";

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

interface Fact { key: string; label: string; value: React.ReactNode; hint?: string; hue: string; icon: IconName }

function heroFacts(d: PackageData, t: (k: string) => string): Fact[] {
  const low = lowestOf(d.lev);
  const flags = flagCount(d.vendors);
  const invited = Math.max(d.bids.tracker.length, d.bids.bids.length);
  const rec = d.p.awarded_vendor || d.lev?.result.recommended?.vendor;
  return [
    { key: "bids", label: t("Bids received"), value: <>{d.bids.bids.length}{invited ? <small> / {invited}</small> : null}</>, hue: "iris", icon: "users",
      hint: d.bids.not_yet_submitted.length ? `${d.bids.not_yet_submitted.length} ${t("still awaited")}` : t("every invited supplier has bid") },
    { key: "low", label: t("Lowest true price"), value: low ? inr(low.leveled_total) : t("Not yet"), hint: low ? low.vendor : t("shown once bids are compared"), hue: "teal", icon: "wallet" },
    { key: "rec", label: t(d.p.awarded_vendor ? "Awarded to" : "Recommended"), value: rec || t("Not decided yet"), hue: "violet", icon: "award",
      hint: d.answer ? `${d.answer.comparable_vendors ?? 0} ${t("comparable bids")}` : undefined },
    { key: "checks", label: t("Supplier checks"), value: flags ? `${flags} ${t("to review")}` : d.vendors.length ? t("All clear") : t("Not run yet"), hue: flags ? "rose" : "green", icon: "shield",
      hint: d.vendors.length ? `${d.vendors.length - flags} ${t("of")} ${d.vendors.length} ${t("verified")}` : undefined },
    { key: "due", label: t("Bid deadline"), value: d.p.deadline ? niceDate(d.p.deadline) : t("Not set"), hint: deadlineHint(d, t), hue: "amber", icon: "calendar" },
  ];
}

/** "Stage 4 of 5 · Supplier awarded next": where the package is, in one chip. */
function StageChip({ steps }: { steps: [string, boolean][] }) {
  const { t } = useApp();
  const done = steps.filter(([, ok]) => ok).length;
  const next = steps.find(([, ok]) => !ok);
  return <span className="pk3-tag" title={steps.map(([l, ok]) => `${ok ? "✓" : "○"} ${t(l)}`).join(" · ")}><Icon name="flag" size={12} />
    {t("Stage")} {Math.min(done + 1, steps.length)} {t("of")} {steps.length}{next ? ` · ${t(next[0])}` : ` · ${t("done")}`}</span>;
}

export function PackageHero({ d }: { d: PackageData }) {
  const { t, feature } = useApp();
  const { ask } = useAssistant();
  const { p } = d;
  const stage = packageStage(p.status);
  return (
    <header className="pk2-hero pk3-hero">
      <span className="pk3-glow" aria-hidden="true" />
      <div className="pk2-hero-top">
        <CategoryTile category={p.category} lg />
        <div className="u-min0 grow">
          <nav className="pk2-crumb" aria-label={t("Breadcrumb")}><Link href="/packages/">{t("Packages & bids")}</Link><Icon name="chevronRight" size={12} /><span>{p.code}</span></nav>
          <h1>{p.code} <span className="title-soft">{p.title}</span></h1>
          <p className="pk-hero-meta">
            {d.answer && !p.awarded_vendor ? <ReadinessChip status={d.answer.award_readiness} /> : <Badge tone={toneOf(stage.tone)}>{t(stage.label)}</Badge>}
            <span className="pk3-tag"><Icon name="layers" size={12} />{humanize(p.category)}</span><span className="pk3-tag"><Icon name="file" size={12} />{t("Reference")} <b className="mono">{p.rfq_ref}</b></span>
            <StageChip steps={packageSteps(d)} />
            {isOpenStage(p.status) && <DeadlineChip deadline={p.deadline} open />}
            {p.opened_early_by && <b>{t("Opened early by")} {p.opened_early_by}</b>}</p>
        </div>
        {feature("ask_why") && <button className="ghost pk3-ask" onClick={() => ask(`Summarise the bids for ${p.code}`)}><Icon name="sparkles" size={15} />{t("Ask about this package")}</button>}
      </div>
      <ul className="pk3-strip" aria-label={t("Package at a glance")}>{heroFacts(d, t).map((f) => (
        <li key={f.key} className={`hue-${f.hue}`} title={f.hint}><span className="pk3-strip-ic"><Icon name={f.icon} size={14} /></span>
          <span className="u-min0"><small>{f.label}</small><b>{f.value}</b></span></li>))}</ul>
    </header>);
}
