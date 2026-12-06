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
import { Icon } from "../icons";
import { Column, DataTable, Hi } from "../table";
import { Empty } from "../ui";
import { Badge, LineTabs, toneOf } from "../x";
import { DeadlineBucket, deadlineInfo, isOpenStage, PackageSummary, stageSteps } from "./pkg-data";
import { DeadlineChip } from "./pkg-ui";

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

/** The full detail of one package, shown inline under its row. */
function RowDetail({ p, s }: { p: PackageRow; s?: PackageSummary }) {
  const { t } = useApp();
  const steps = stageSteps(p.status, s?.bidsIn ?? 0, !!s?.vendors.some((v) => v.label !== "NOT_CHECKED"), !!s?.lev);
  return (
    <div className="detail-grid">
      <div><span>{t("Reference")}</span><b className="mono">{p.rfq_ref}</b></div>
      <div><span>{t("Category")}</span><b>{humanize(p.category)}</b></div>
      <div><span>{t("Bid deadline")}</span><b>{p.deadline ? niceDate(p.deadline) : t("No deadline set")}</b></div>
      <div><span>{t("Progress")}</span><b>{steps.filter((x) => x[1]).length} {t("of")} {steps.length} {t("steps done")}</b></div>
      {s && s.awaited.length > 0 && <div className="u-span-all"><span>{t("Still waiting for bids from")}</span><b>{s.awaited.join(", ")}</b></div>}
      {s?.answer?.blockers?.length ? <div className="u-span-all"><span>{t("Blocking the award")}</span><b>{s.answer.blockers[0]}</b></div> : null}
      {s?.answer?.conditions?.length ? <div className="u-span-all"><span>{t("Watch out for")}</span><ul className="pk-ul">{s.answer.conditions.slice(0, 3).map((c) => <li key={c}>{c}</li>)}</ul></div> : null}
      {p.award_reason && <div className="u-span-all"><span>{t("Reason recorded")}</span><b>{p.award_reason}</b></div>}
      <div className="detail-actions"><Link className="btn sm" href={`/package/?id=${p.id}`}>{t("Open package")}<Icon name="arrowRight" size={13} /></Link></div>
    </div>);
}

function usePackageColumns(sums: Record<string, PackageSummary>): Column<PackageRow>[] {
  const { t } = useApp();
  const na = (s: string) => <span className="na">{t(s)}</span>;
  return [
    { key: "code", header: t("Package"), sort: (p) => p.code, text: (p) => `${p.code} ${p.title}`,
      cell: (p, q) => <div><Link href={`/package/?id=${p.id}`} className="strong"><Hi text={p.code} q={q} /></Link>
        <div className="small muted"><Hi text={p.title} q={q} /> · {humanize(p.category)}</div></div> },
    { key: "stage", header: t("Stage"), sort: (p) => STAGE_ORDER[p.status] ?? 9, text: (p) => packageStage(p.status).label,
      cell: (p) => { const s = packageStage(p.status); return <div className="pk-stage"><Badge tone={toneOf(s.tone === "warn" ? "warn" : s.tone === "ok" ? "ok" : "")}>{t(s.label)}</Badge>
        <DeadlineChip deadline={p.deadline} open={isOpenStage(p.status)} /></div>; } },
    { key: "bids", header: t("Bids"), align: "right", sort: (p) => sums[p.id]?.bidsIn ?? 0, text: (p) => String(sums[p.id]?.bidsIn ?? ""),
      cell: (p) => { const s = sums[p.id]; return s ? <span className="tnum">{s.bidsIn}{s.invited ? <span className="muted"> / {Math.max(s.invited, s.bidsIn)}</span> : null}</span> : "…"; } },
    { key: "low", header: t("Lowest true price"), align: "right", width: 170, sort: (p) => sums[p.id]?.lowest?.leveled_total ?? 0, text: (p) => inr(sums[p.id]?.lowest?.leveled_total),
      tip: t("Quoted price plus anything the supplier left out, so bids compare like for like."),
      cell: (p) => { const lo = sums[p.id]?.lowest; const rec = p.awarded_vendor || sums[p.id]?.recommended; return lo ? <div><b className="tnum">{inr(lo.leveled_total)}</b>
        <div className="small muted">{p.awarded_vendor ? t("Awarded to") : t("Recommended")}: {rec || t("not decided")}</div></div>
        : na(isOpenStage(p.status) ? "After bids open" : "Not comparable yet"); } },
    { key: "ready", header: t("Award readiness"), sort: (p) => sums[p.id]?.readiness || "",
      cell: (p) => { const r = sums[p.id]?.readiness; if (p.awarded_vendor) return <Badge tone="ok">{t("Awarded")}</Badge>;
        if (!r) return na("Not compared yet"); const x = READINESS[r]; return <Badge tone={toneOf(x.tone)}>{t(x.label)}</Badge>; } },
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
