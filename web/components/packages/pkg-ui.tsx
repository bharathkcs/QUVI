"use client";
/** Small visual pieces of the package screens: category tile, stage track, deadline chip and supplier avatar. */
import { useApp } from "@/lib/app";
import { trust } from "@/lib/humanize";
import { Icon, IconName } from "../icons";
import { Badge, toneOf } from "../x";
import { categoryLook, deadlineInfo, hueOf, initialsOf } from "./pkg-data";

export function CategoryTile({ category, lg }: { category: string; lg?: boolean }) {
  const { icon, hue } = categoryLook(category);
  return <span className={`pk-cat hue-${hue} ${lg ? "lg" : ""}`} aria-hidden="true"><Icon name={icon} size={lg ? 24 : 18} /></span>;
}

/** The package's stages as dots on a line; `mini` drops the labels (cards), the full one labels each stage. */
export function StageTrack({ steps, mini }: { steps: [string, boolean][]; mini?: boolean }) {
  const { t } = useApp();
  const now = steps.findIndex((s) => !s[1]);
  const done = steps.filter((s) => s[1]).length;
  return (
    <ol className={`pk-track ${mini ? "mini" : ""}`} aria-label={`${t("Progress")}: ${done} / ${steps.length}`}>
      {steps.map(([label, ok], i) => (
        <li key={label} className={ok ? "on" : i === now ? "now" : ""} aria-current={i === now ? "step" : undefined} title={t(label)}>
          <span className="pk-dot" aria-hidden="true">{ok ? <Icon name="check" size={mini ? 11 : 12} strokeWidth={3} /> : i + 1}</span>
          {!mini && <span className="pk-step-l">{t(label)}</span>}
          {mini && <span className="sr-only">{t(label)}{ok ? `: ${t("done")}` : ""}</span>}
        </li>))}
    </ol>);
}

/** "Closes in 3 days" with a tone: red when overdue, amber this week. */
export function DeadlineChip({ deadline, open }: { deadline?: string | null; open: boolean }) {
  const { t } = useApp();
  const { days, bucket } = deadlineInfo(deadline, open);
  if (days == null) return <span className="na">{t("No deadline set")}</span>;
  if (!open) return <span className="x-plain"><Icon name="lock" size={12} />{t("Bidding closed")}</span>;
  const text = days > 0 ? `${t("Closes in")} ${days} ${t(days === 1 ? "day" : "days")}` : days === 0 ? t("Closes today")
    : `${t("Closed")} ${-days} ${t(-days === 1 ? "day" : "days")} ${t("ago")}`;
  return <Badge tone={bucket === "overdue" ? "crit" : bucket === "week" ? "attn" : "neutral"}>{text}</Badge>;
}

export function SupplierAvatar({ name, lg }: { name: string; lg?: boolean }) {
  return <span className={`pk-av hue-${hueOf(name)} ${lg ? "lg" : ""}`} aria-hidden="true">{initialsOf(name)}</span>;
}

/** A supplier's check result as a chip, with an icon so it never relies on colour alone. */
export function TrustBadge({ label }: { label: string }) {
  const { t } = useApp();
  const x = trust(label);
  return <Badge tone={toneOf(x.tone)}>{t(x.label)}</Badge>;
}

/** A labelled figure inside a card ("Lowest true price · INR 4.00 Cr"). */
export function Figure({ label, value, tone, sub }: { label: string; value: React.ReactNode; tone?: string; sub?: React.ReactNode }) {
  return (
    <div className={`pk-fig ${tone || ""}`}>
      <span className="pk-fig-l">{label}</span>
      <b className="pk-fig-v">{value}</b>
      {sub && <span className="pk-fig-s">{sub}</span>}
    </div>);
}

export interface FactTile { icon: IconName; hue: string; label: string; value: string; hint?: string; meter?: number; who?: string }

/** Key facts as slim rows: a coloured icon, a small label and the value. Shared by the package and equipment rows. */
export function FactTiles({ items }: { items: FactTile[] }) {
  return (
    <ul className="pk2-tiles">{items.map((f) => (
      <li key={f.label} className={`hue-${f.hue}`}><span className="pk2-tile-ic"><Icon name={f.icon} size={15} /></span>
        <span className="u-min0"><span className="pk2-tile-l">{f.label}</span>
          <b className="pk2-tile-v" title={f.value}>{f.who && <SupplierAvatar name={f.who} />}{f.value}</b>
          {f.hint && <span className="pk2-tile-h">{f.hint}</span>}</span></li>))}</ul>);
}
