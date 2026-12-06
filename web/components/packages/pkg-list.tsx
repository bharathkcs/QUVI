"use client";
/** The packages list: one table. Stage tabs and category / deadline filters on top; search, sort, expandable rows,
 *  pages and CSV export come from DataTable, so it stays tidy with 5 packages or 500. */
import Link from "next/link";
import { useMemo, useState } from "react";
import { inr } from "@/lib/api";
import { useApp } from "@/lib/app";
import { humanize, niceDate, packageStage } from "@/lib/humanize";
import type { PackageRow } from "@/lib/models";
import { READINESS } from "../answerhero";
import { Icon, IconName } from "../icons";
import { Column, DataTable, Hi } from "../table";
import { Empty } from "../ui";
import { Badge, LineTabs, toneOf } from "../x";
import { DeadlineBucket, deadlineInfo, isOpenStage, PackageSummary, stageSteps } from "./pkg-data";
import { CategoryTile, DeadlineChip, FactTile, FactTiles, StageTrack, SupplierAvatar } from "./pkg-ui";

type StageKey = "all" | "collecting" | "ready" | "awarded";
export interface Filters { cat: string; stage: StageKey; due: "all" | DeadlineBucket }
export const NO_FILTERS: Filters = { cat: "", stage: "all", due: "all" };

const STAGE_OF: Record<string, StageKey> = { draft: "collecting", open: "collecting", sealed: "collecting", closing: "collecting", awaiting_award: "ready", awarded: "awarded" };
const STAGE_ORDER: Record<string, number> = { awaiting_award: 0, open: 1, sealed: 1, closing: 1, draft: 2, awarded: 3, cancelled: 4 };
const STAGE_KEYS: StageKey[] = ["all", "collecting", "ready", "awarded"];

function matches(p: PackageRow, f: Filters): boolean {
  if (f.cat && p.category !== f.cat) return false;
  if (f.stage !== "all" && STAGE_OF[p.status] !== f.stage) return false;
  if (f.due !== "all" && deadlineInfo(p.deadline, isOpenStage(p.status)).bucket !== f.due) return false;
  return true;
}

export function useFiltered(ps: PackageRow[], f: Filters): PackageRow[] {
  return useMemo(() => ps.filter((p) => matches(p, f)), [ps, f]);
}

/** Filters start from the address, so links such as /packages/?stage=ready open the right list. */
export function useListState() {
  const [f, setF] = useState<Filters>(() => {
    if (typeof window === "undefined") return NO_FILTERS;
    const st = new URLSearchParams(location.search).get("stage") as StageKey | null;
    return { ...NO_FILTERS, stage: st && STAGE_KEYS.includes(st) ? st : "all" };
  });
  return { f, setF };
}

interface BarProps { ps: PackageRow[]; f: Filters; set: (f: Filters) => void }

/** Stage tabs (with counts) over the table. */
export function StageTabs({ ps, f, set }: BarProps) {
  const { t } = useApp();
  const n = (k: StageKey) => (k === "all" ? ps.length : ps.filter((p) => STAGE_OF[p.status] === k).length);
  const labels: Record<StageKey, string> = { all: "All packages", collecting: "Collecting bids", ready: "Ready to award", awarded: "Awarded" };
  return (
    <div className="pk-bar">
      <LineTabs label={t("Stage")} idPrefix="stage" panels={false} cur={f.stage} onPick={(k) => set({ ...f, stage: k as StageKey })}
        tabs={STAGE_KEYS.map((k) => ({ key: k, label: t(labels[k]), count: n(k) }))} />
    </div>);
}

/** Category and deadline pickers, shown in the table's toolbar next to search. */
export function FilterSelects({ ps, f, set }: BarProps) {
  const { t } = useApp();
  const cats = Array.from(new Set(ps.map((p) => p.category))).sort();
  return (
      <div className="pk-selects">
        <label>{t("Category")}<select value={f.cat} onChange={(e) => set({ ...f, cat: e.target.value })}><option value="">{t("All categories")}</option>
          {cats.map((c) => <option key={c} value={c}>{humanize(c)}</option>)}</select></label>
        <label>{t("Bid deadline")}<select value={f.due} onChange={(e) => set({ ...f, due: e.target.value as Filters["due"] })}>
          <option value="all">{t("Any time")}</option><option value="overdue">{t("Deadline passed")}</option>
          <option value="week">{t("Closing within 7 days")}</option><option value="later">{t("Later")}</option><option value="none">{t("No deadline set")}</option></select></label>
        {(f.cat || f.due !== "all") && <button type="button" className="subtle sm" onClick={() => set({ ...f, cat: "", due: "all" })}><Icon name="close" size={13} />{t("Clear filters")}</button>}
      </div>
  );
}

/** The full detail of one package, shown inline under its row: one panel with progress, key facts and next steps. */
const NEXT_ICON: Record<string, IconName> = { bad: "xCircle", warn: "alert", info: "info", ok: "checkCircle" };

function factTiles(p: PackageRow, s: PackageSummary | undefined, t: (k: string) => string): FactTile[] {
  const invited = s ? Math.max(s.invited, s.bidsIn) : 0;
  const dl = p.deadline ? deadlineInfo(p.deadline, isOpenStage(p.status)) : null;
  const who = p.awarded_vendor || s?.recommended || "";
  return [
    { icon: "file", hue: "iris", label: t("Reference"), value: p.rfq_ref, hint: humanize(p.category) },
    { icon: "calendar", hue: "sky", label: t("Bid deadline"), value: p.deadline ? niceDate(p.deadline) : t("Not set"), hint: dl?.days == null ? undefined : !isOpenStage(p.status) ? t("bidding closed") : dl.days < 0 ? t("deadline passed") : dl.days === 0 ? t("closes today") : `${dl.days} ${t(dl.days === 1 ? "day left" : "days left")}` },
    { icon: "users", hue: "teal", label: t("Bids received"), value: s ? `${s.bidsIn} ${t("of")} ${invited}` : "…", meter: s && invited ? s.bidsIn / invited : 0,
      hint: s ? (s.awaited.length ? `${s.awaited.length} ${t("still to bid")}` : t("everyone has bid")) : undefined },
    { icon: "shield", hue: s?.flags ? "rose" : "green", label: t("Supplier checks"), value: s ? (s.flags ? `${s.flags} ${t("to review")}` : t("All clear")) : "…",
      hint: s ? `${s.vendors.length - s.flags} ${t("of")} ${s.vendors.length} ${t("verified")}` : undefined },
    { icon: "wallet", hue: "amber", label: t("Lowest true price"), value: s?.lowest ? inr(s.lowest.leveled_total) : t("Not compared yet"), hint: s?.lowest?.vendor },
    { icon: "award", hue: "violet", label: t(p.awarded_vendor ? "Awarded to" : "Recommended"), value: who || t("Not decided"), who: who || undefined,
      hint: s?.comparable ? `${s.comparable} ${t("comparable bids")}` : undefined },
  ];
}

/** A ring that fills with the share of stages done. */
function ProgressRing({ done, total }: { done: number; total: number }) {
  const { t } = useApp();
  const r = 26, c = 2 * Math.PI * r, f = total ? done / total : 0;
  return (
    <div className="pk2-ring" role="img" aria-label={`${done} ${t("of")} ${total} ${t("stages done")}`}>
      <svg viewBox="0 0 64 64" aria-hidden="true"><circle cx="32" cy="32" r={r} className="bg" /><circle cx="32" cy="32" r={r} className="fg" strokeDasharray={`${c * f} ${c}`} /></svg>
      <span><b>{done}/{total}</b><small>{t("stages")}</small></span>
    </div>);
}

function RowDetail({ p, s }: { p: PackageRow; s?: PackageSummary }) {
  const { t } = useApp();
  const steps = stageSteps(p.status, s?.bidsIn ?? 0, !!s?.vendors.some((v) => v.label !== "NOT_CHECKED"), !!s?.lev);
  const done = steps.filter(([, ok]) => ok).length;
  const cur = steps.findIndex(([, ok]) => !ok);
  return (
    <div className="pk2-detail pk2-detail-x">
      <section className="pk2-sec"><h3>{t("Progress")}</h3>
        <div className="pk2-prog"><ProgressRing done={done} total={steps.length} />
          <ol className="pk2-steps">{steps.map(([label, ok], i) => <li key={label} className={ok ? "on" : i === cur ? "cur" : ""}><span><Icon name={ok ? "check" : "clock"} size={11} strokeWidth={2.6} /></span>{t(label)}</li>)}</ol></div></section>
      <section className="pk2-sec"><h3>{t("Key facts")}</h3>
        <FactTiles items={factTiles(p, s, t)} /></section>
      <section className="pk2-sec"><h3>{t("What to do next")}</h3>
        <ul className="pk2-next">{nextSteps(p, s, t).map(([tone, text]) => <li key={text} className={tone}><Icon name={NEXT_ICON[tone] || "info"} size={15} /><span>{text}</span></li>)}</ul></section>
      <footer className="pk2-actions">
        {s?.lev && <Link className="btn ghost sm" href={`/package/?id=${p.id}#compare`}><Icon name="scale" size={13} />{t("Compare bids")}</Link>}
        <Link className="btn sm" href={`/package/?id=${p.id}`}>{t("Open package")}<Icon name="arrowRight" size={13} /></Link></footer>
    </div>);
}

/** The short to-do list for a package: blockers first, then conditions, waiting suppliers or the recorded reason. */
function nextSteps(p: PackageRow, s: PackageSummary | undefined, t: (k: string) => string): [string, string][] {
  if (p.awarded_vendor) return [["ok", p.award_reason || `${t("Awarded to")} ${p.awarded_vendor}`]];
  const out: [string, string][] = [
    ...(s?.answer?.blockers || []).slice(0, 2).map((x): [string, string] => ["bad", x]),
    ...(s?.answer?.conditions || []).slice(0, 2).map((x): [string, string] => ["warn", x]),
    ...(s && s.awaited.length ? [["info", `${t("Waiting for bids from")} ${s.awaited.join(", ")}`] as [string, string]] : []),
  ];
  return out.length ? out : [["info", t(isOpenStage(p.status) ? "Bids are still coming in." : "Review the comparison and award.")]];
}

function PackageCell({ p, q }: { p: PackageRow; q: string }) {
  const { t } = useApp();
  return (
    <div className="pk2-pkg"><CategoryTile category={p.category} />
      <div className="u-min0"><Link href={`/package/?id=${p.id}`} className="pk2-code"><Hi text={p.code} q={q} /></Link>
        <div className="pk2-sub"><Hi text={p.title} q={q} /> · {t(humanize(p.category))}</div></div></div>);
}

function StageCell({ p, s }: { p: PackageRow; s?: PackageSummary }) {
  const { t } = useApp();
  const st = packageStage(p.status);
  const steps = stageSteps(p.status, s?.bidsIn ?? 0, !!s?.vendors.some((v) => v.label !== "NOT_CHECKED"), !!s?.lev);
  return (
    <div className="pk2-stage"><span className="pk2-stage-l">{t(st.label)}<DeadlineChip deadline={p.deadline} open={isOpenStage(p.status)} /></span>
      <StageTrack steps={steps} mini />
      {s && <span className="pk2-bidsin">{s.bidsIn} {t("of")} {Math.max(s.invited, s.bidsIn)} {t("bids in")}{s.flags > 0 && <> · <span className="pk2-flag">{s.flags} {t("supplier flag")}</span></>}</span>}</div>);
}

function PriceCell({ p, s }: { p: PackageRow; s?: PackageSummary }) {
  const { t } = useApp();
  const lo = s?.lowest;
  const rec = p.awarded_vendor || s?.recommended;
  if (!lo) return <span className="na">{t(isOpenStage(p.status) ? "After bids open" : "Not comparable yet")}</span>;
  return <div className="pk2-price"><b className="tnum">{inr(lo.leveled_total)}</b>
    {rec && <span className="pk2-rec"><SupplierAvatar name={rec} />{rec}</span>}</div>;
}

function usePackageColumns(sums: Record<string, PackageSummary>): Column<PackageRow>[] {
  const { t } = useApp();
  return [
    { key: "code", header: t("Package"), sort: (p) => p.code, text: (p) => `${p.code} ${p.title}`, cell: (p, q) => <PackageCell p={p} q={q} /> },
    { key: "stage", header: t("Stage"), sort: (p) => STAGE_ORDER[p.status] ?? 9, text: (p) => packageStage(p.status).label, cell: (p) => <StageCell p={p} s={sums[p.id]} /> },
    { key: "low", header: t("Lowest true price"), sort: (p) => sums[p.id]?.lowest?.leveled_total ?? 0, text: (p) => inr(sums[p.id]?.lowest?.leveled_total),
      tip: t("Quoted price plus anything the supplier left out, so bids compare like for like."), cell: (p) => <PriceCell p={p} s={sums[p.id]} /> },
    { key: "ready", header: t("Readiness"), sort: (p) => sums[p.id]?.readiness || "",
      tip: t("Can this package be awarded now? Ready: yes. Ready, with conditions: yes, after you confirm a few points. Not ready: a question must be answered first. Shown once bids are compared."),
      cell: (p) => { const r = sums[p.id]?.readiness; if (p.awarded_vendor) return <Badge tone="ok">{t("Awarded")}</Badge>;
        if (!r) return <span className="na">{t("Not compared yet")}</span>; const x = READINESS[r]; return <Badge tone={toneOf(x.tone)}>{t(x.label)}</Badge>; } },
    { key: "next", header: "", align: "right",
      cell: (p) => <Link className={`btn sm ${p.status === "awaiting_award" ? "" : "ghost"}`} href={`/package/?id=${p.id}`}>{t(p.status === "awaiting_award" ? "Review" : "Open")}
        <Icon name="arrowRight" size={13} /></Link> },
  ];
}

export function PackageTable({ rows, sums, onClear, toolbar }: { rows: PackageRow[]; sums: Record<string, PackageSummary>; onClear: () => void; toolbar?: React.ReactNode }) {
  const { t } = useApp();
  const cols = usePackageColumns(sums);
  return (
    <DataTable rows={rows} columns={cols} rowKey={(p) => p.id} searchText={(p) => `${p.code} ${p.title} ${p.rfq_ref} ${p.category} ${p.awarded_vendor || ""}`}
      searchPlaceholder={t("Search code, item, supplier or reference")} exportName="packages" noun="packages" initialSort={{ key: "stage", dir: "asc" }}
      expand={(p) => <RowDetail p={p} s={sums[p.id]} />} toolbar={toolbar}
      empty={<Empty icon="filter" tone="grey" title={t("No packages match these filters.")} action={<button className="ghost sm" onClick={onClear}>{t("Clear filters")}</button>} />} />);
}
