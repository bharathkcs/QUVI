"use client";
/** Compare & award: every bid as one row of a full table, built to scale to many suppliers. Search, quick filters
 *  (comparable, need answers, verified), column filters, sortable headers, a column chooser, "compare only the ticked
 *  suppliers", paging and CSV export. The best value in each column is marked. A row opens how its true price was
 *  built up from the quote, line by line (each line opens its source), and every term the supplier stated. */
import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { api, inr } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import { confidenceWord, humanize, trust as trustWord } from "@/lib/humanize";
import type { LevelingEnvelope, VendorRow } from "@/lib/models";
import type { SourceItem, Waterfall, WaterfallStep, WaterfallVendor } from "@/lib/types";
import { Icon } from "../icons";
import { Column, DataTable, Facet } from "../table";
import { SourceRef, useOpenSource } from "../ui";
import { SupplierAvatar, TrustBadge } from "./pkg-ui";

type LevVendor = LevelingEnvelope["result"]["vendors"][number];
const PAGE = 10;
const BLOCK_TEXT: Record<string, string> = {
  NOT_COMPARABLE_WITHOUT_CLARIFICATION: "Some scope is not priced. Ask the supplier before this bid can be compared.",
  MISSING_TOTAL: "The bid has no total price.", CURRENCY_UNKNOWN: "The currency of the bid is not clear.",
};
const TERMS: [string, string][] = [["validity", "Price valid for"], ["warranty", "Warranty"], ["payment_terms", "Payment"], ["price_escalation", "Price changes"], ["taxes", "Taxes"]];

interface Row { v: LevVendor; rank: number; extras: number; wf?: WaterfallVendor; trust: string; rec: boolean }

const extrasOf = (v: LevVendor) => v.adders.reduce((s, a) => s + (a.amount ?? 0), 0);

function rankRows(vs: LevVendor[], wf: Waterfall | null, label: Record<string, string>, rec?: string): Row[] {
  const by = (x: LevVendor) => x.leveled_total ?? Number.MAX_SAFE_INTEGER;
  return [...vs].sort((a, b) => by(a) - by(b) || (a.quoted_total ?? 0) - (b.quoted_total ?? 0))
    .map((v, i) => ({ v, rank: i + 1, extras: extrasOf(v), wf: wf?.vendors.find((w) => w.vendor === v.vendor),
      trust: label[v.vendor] || v.trust_label || "", rec: v.vendor === rec }));
}

/** Steps from quoted to true price: from the waterfall when there is one, otherwise from the leveled bid. */
function stepsOf(r: Row, t: (k: string) => string): WaterfallStep[] {
  if (r.wf?.steps.length) return r.wf.steps;
  return [
    { step: "quoted_total", label: t("Quoted price"), amount: r.v.quoted_total, running_total: r.v.quoted_total, source_ids: r.v.quoted_source_id ? [r.v.quoted_source_id] : [] },
    ...r.v.adders.map((a): WaterfallStep => ({ step: "adder", label: a.scope, amount: a.amount, running_total: null, source_ids: a.source_ids, basis: a.basis })),
    { step: "leveled_total", label: t("True price"), amount: r.v.leveled_total, running_total: r.v.leveled_total },
  ];
}

/** The condition text a supplier gave for a term, or "". */
const termText = (v: LevVendor, cat: string) => v.conditions.find((x) => x.category === cat)?.text || "";

/** A short term ("90 days", "60 months") from a condition's text. */
function termOf(v: LevVendor, cat: string): string {
  const c = termText(v, cat);
  const m = /(\d+\s*%?\s*(?:days?|months?|years?|weeks?)?)/i.exec(c);
  return c ? (m ? m[1].trim() : c) : "";
}

/** A number for ranking a term: months for warranty, days for validity. */
function termNum(v: LevVendor, cat: string): number | null {
  const m = /(\d+)\s*(day|month|year|week)?/i.exec(termText(v, cat));
  if (!m) return null;
  const n = Number(m[1]), u = (m[2] || "").toLowerCase();
  return u === "year" ? n * 12 : u === "week" ? n * 7 : n;
}

/** Suppliers holding the best value of a measure (needs at least two values to compare). */
function bestSet(rows: Row[], score: (r: Row) => number | null, high = false): Set<string> {
  const vals = rows.map((r) => [r.v.vendor, score(r)] as const).filter((x): x is readonly [string, number] => x[1] != null);
  if (vals.length < 2) return new Set();
  const target = high ? Math.max(...vals.map((x) => x[1])) : Math.min(...vals.map((x) => x[1]));
  return new Set(vals.filter((x) => x[1] === target).map((x) => x[0]));
}

const Best = ({ on, children }: { on: boolean; children: ReactNode }) => (on ? <span className="cb4-best">{children}</span> : <>{children}</>);

function StepLine({ st, open }: { st: WaterfallStep; open: (sid?: string) => void }) {
  const { t } = useApp();
  const total = st.step === "quoted_total" || st.step === "leveled_total";
  const sid = st.source_ids?.[0];
  const sign = !total && st.amount != null ? (st.amount >= 0 ? "+ " : "− ") : "";
  return (
    <li className={`cb-step ${st.step === "leveled_total" ? "end" : total ? "start" : "cb-added"}`}>
      <span className="cb-step-l">{t(st.label)}{st.computed && <small> ({t("computed")})</small>}</span>
      <span className="cb-step-v">{st.amount == null ? <span className="na">{t("Not priced")}</span> : <>{sign}{inr(Math.abs(st.amount))}</>}</span>
      {sid ? <button type="button" className="ghost sm wf-btn" title={t("See the line in the document")} onClick={() => open(sid)}><Icon name="file" size={13} />{t("Source")}</button>
        : <span className="cb-step-ns" />}
    </li>);
}

/** The opened row: how the true price was built up, and every term in full with its source. */
function RowDetail({ r, open }: { r: Row; open: (sid?: string) => void }) {
  const { t } = useApp();
  const blocked = r.v.leveled_total == null;
  return (
    <div className="cb4-detail">
      <section><h4>{t("How the true price was built")}</h4>
        <ol className="cb-steps">{stepsOf(r, t).map((s, i) => <StepLine key={`${s.step}-${i}`} st={s} open={open} />)}</ol>
        {blocked && (r.wf?.block_reasons.length ?? 0) > 0 && <p className="cb-block"><Icon name="alert" size={14} />{r.wf?.block_reasons.map((b) => t(BLOCK_TEXT[b] || humanize(b))).join(" ")}</p>}</section>
      <section><h4>{t("Terms")}</h4>
        <dl className="cb-terms">
          <div><dt>{t("Delivery time")}</dt><dd>{r.v.delivery_weeks ? `${r.v.delivery_weeks} ${t("weeks")}` : <span className="na">{t("Not stated")}</span>}</dd></div>
          {TERMS.map(([cat, name]) => { const c = r.v.conditions.find((x) => x.category === cat); const sid = c?.source_ids[0];
            return <div key={cat}><dt>{t(name)}</dt><dd>{c ? c.text : <span className="na">{t("Not stated by supplier")}</span>}
              {sid && <button type="button" className="cb-src" title={t("See the line in the document")} onClick={() => open(sid)}><Icon name="file" size={12} /></button>}</dd></div>; })}
        </dl></section>
    </div>);
}

type T = (k: string) => string;

function priceColumns(rows: Row[], low: number, t: T): Column<Row>[] {
  const bestTrue = bestSet(rows, (r) => r.v.leveled_total ?? null);
  return [
    { key: "quoted", header: t("Quoted"), align: "right", sort: (r) => r.v.quoted_total ?? null, text: (r) => inr(r.v.quoted_total), cell: (r) => inr(r.v.quoted_total) },
    { key: "extras", header: t("Left out, added"), align: "right", tip: t("Scope the supplier did not price, added back at a fair rate so every bid covers the same scope."),
      sort: (r) => r.extras, text: (r) => (r.extras ? inr(r.extras) : ""), cell: (r) => (r.extras ? <span className="cb-add">+ {inr(r.extras)}</span> : <span className="muted">—</span>) },
    { key: "true", header: t("True price"), align: "right", tip: t("Quoted price plus everything the supplier left out."),
      sort: (r) => r.v.leveled_total ?? null, text: (r) => inr(r.v.leveled_total),
      cell: (r) => (r.v.leveled_total == null ? <span className="na">{t("Not comparable yet")}</span> : <Best on={bestTrue.has(r.v.vendor)}><b>{inr(r.v.leveled_total)}</b></Best>) },
    { key: "gap", header: t("vs lowest"), align: "right", sort: (r) => (r.v.leveled_total != null && low ? r.v.leveled_total - low : null),
      text: (r) => (r.v.leveled_total != null && low ? `${(((r.v.leveled_total - low) / low) * 100).toFixed(1)}%` : ""),
      cell: (r) => (r.v.leveled_total == null || !low ? <span className="na">—</span> : r.v.leveled_total === low ? <span className="muted">{t("Lowest")}</span>
        : <span className="cb-diff">+{(((r.v.leveled_total - low) / low) * 100).toFixed(1)}%</span>) },
  ];
}

function termColumns(rows: Row[], t: T): Column<Row>[] {
  const fast = bestSet(rows, (r) => r.v.delivery_weeks ?? null);
  const warr = bestSet(rows, (r) => termNum(r.v, "warranty"), true);
  const valid = bestSet(rows, (r) => termNum(r.v, "validity"), true);
  const short = (cat: string, best?: Set<string>) => function TermCell(r: Row): ReactNode {
    const x = termOf(r.v, cat);
    return x ? <span title={termText(r.v, cat)}><Best on={!!best?.has(r.v.vendor)}>{x}</Best></span> : <span className="na">—</span>;
  };
  const long = (cat: string) => function LongCell(r: Row): ReactNode {
    const x = termText(r.v, cat);
    return x ? <span className="cb4-clip" title={x}>{x}</span> : <span className="na">—</span>;
  };
  return [
    { key: "delivery", header: t("Delivery"), align: "right", sort: (r) => r.v.delivery_weeks ?? null, text: (r) => (r.v.delivery_weeks ? `${r.v.delivery_weeks}` : ""),
      cell: (r) => (r.v.delivery_weeks ? <Best on={fast.has(r.v.vendor)}>{r.v.delivery_weeks} {t("wk")}</Best> : <span className="na">—</span>) },
    { key: "warranty", header: t("Warranty"), sort: (r) => termNum(r.v, "warranty"), text: (r) => termText(r.v, "warranty"), cell: short("warranty", warr) },
    { key: "validity", header: t("Price valid"), sort: (r) => termNum(r.v, "validity"), text: (r) => termText(r.v, "validity"), cell: short("validity", valid) },
    { key: "payment", header: t("Payment"), text: (r) => termText(r.v, "payment_terms"), cell: long("payment_terms") },
    { key: "escalation", header: t("Price changes"), text: (r) => termText(r.v, "price_escalation"), cell: long("price_escalation") },
    { key: "taxes", header: t("Taxes"), text: (r) => termText(r.v, "taxes"), cell: long("taxes") },
  ];
}

interface Pick { picked: Set<string>; flip: (v: string) => void }

function baseColumns(t: T, pick: Pick): Column<Row>[] {
  return [
    { key: "pick", header: <span className="sr-only">{t("Select")}</span>, width: 36,
      cell: (r) => <input type="checkbox" className="cb4-pick" checked={pick.picked.has(r.v.vendor)} onChange={() => pick.flip(r.v.vendor)} aria-label={`${t("Select")} ${r.v.vendor}`} /> },
    { key: "rank", header: "#", width: 44, sort: (r) => r.rank, cell: (r) => <span className={`cb-rank ${r.rec ? "first" : ""}`}>{r.rank}</span> },
    { key: "supplier", header: t("Supplier"), sort: (r) => r.v.vendor, text: (r) => r.v.vendor,
      cell: (r) => <span className="cb4-who"><SupplierAvatar name={r.v.vendor} /><span className="u-min0"><b>{r.v.vendor}</b>
        {r.rec && <span className="cb4-rec"><Icon name="award" size={11} />{t("Recommended")}</span>}</span></span> },
    { key: "checks", header: t("Checks"), filter: (r) => (r.trust ? trustWord(r.trust).label : t("Not checked")), text: (r) => r.trust,
      cell: (r) => (r.trust ? <TrustBadge label={r.trust} /> : <span className="na">{t("Not checked")}</span>) },
  ];
}

const DEFAULT_HIDDEN = ["payment", "escalation", "taxes"];

/** Which optional columns are shown; the supplier, tick box and rank always are. */
function ColumnPicker({ cols, hidden, setHidden }: { cols: Column<Row>[]; hidden: string[]; setHidden: (h: string[]) => void }) {
  const { t } = useApp();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {                                    // a click outside the menu, or Escape, closes it
    if (!open) return;
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { e.preventDefault(); setOpen(false); } };
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  const optional = cols.filter((c) => !["pick", "rank", "supplier"].includes(c.key));
  return (
    <div className="cb4-cols" ref={box}>
      <button type="button" className="ghost sm" aria-expanded={open} onClick={() => setOpen(!open)}><Icon name="layers" size={14} />{t("Columns")} ({optional.length - hidden.length}/{optional.length})</button>
      {open && <div className="cb4-cols-pop" role="group" aria-label={t("Columns to show")}>
        {optional.map((c) => <label key={c.key}><input type="checkbox" checked={!hidden.includes(c.key)}
          onChange={() => setHidden(hidden.includes(c.key) ? hidden.filter((h) => h !== c.key) : [...hidden, c.key])} />{typeof c.header === "string" ? c.header : c.key}</label>)}
        <button type="button" className="subtle sm" onClick={() => setHidden([])}>{t("Show all")}</button></div>}
    </div>);
}

function facets(t: T): Facet<Row>[] {
  return [
    { key: "ok", label: t("Comparable"), test: (r) => r.v.leveled_total != null },
    { key: "open", label: t("Need answers"), test: (r) => r.v.leveled_total == null },
    { key: "verified", label: t("Verified"), test: (r) => r.trust === "VERIFIED" },
  ];
}

function useSources(lev: LevelingEnvelope, wf: Waterfall | null | undefined) {
  const srcList: (SourceItem | SourceRef)[] = [...(wf?.sources ?? []), ...lev.sources];
  const sources: Record<string, SourceRef> = Object.fromEntries(srcList.filter((s) => (s as SourceItem).id).map((s) => [(s as SourceItem).id as string, s as SourceRef]));
  const openSrc = useOpenSource(sources);
  return (sid?: string) => { if (sid) openSrc(sources[sid]); };
}

export function CompareBoard({ pkgId, lev, vendors }: { pkgId: string; lev: LevelingEnvelope; vendors: VendorRow[] }) {
  const { t, tick } = useApp();
  const [wf] = useLoad(() => api<Waterfall>(`/packages/${pkgId}/leveling/waterfall`).catch(() => null), [pkgId, tick]);
  const label = useMemo(() => Object.fromEntries(vendors.map((v) => [v.name, v.label])), [vendors]);
  const rec = lev.result.recommended?.vendor;
  const rows = rankRows(lev.result.vendors.filter((v) => v.quoted_total != null), wf ?? null, label, rec);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [only, setOnly] = useState(false);
  const [hidden, setHidden] = useState<string[]>(DEFAULT_HIDDEN);
  const open = useSources(lev, wf);
  const flip = (v: string) => setPicked((s) => { const n = new Set(s); if (n.has(v)) n.delete(v); else n.add(v); return n; });
  const low = rows.find((x) => x.v.leveled_total != null)?.v.leveled_total ?? 0;
  const shown = only && picked.size ? rows.filter((r) => picked.has(r.v.vendor)) : rows;
  const all = [...baseColumns(t, { picked, flip }), ...priceColumns(shown, low, t), ...termColumns(shown, t)];
  const conf = confidenceWord(lev.confidence);
  const toolbar = <>
    <button type="button" className={`sm ${only ? "" : "ghost"}`} aria-pressed={only} disabled={!picked.size && !only} onClick={() => setOnly(!only)}>
      <Icon name="scale" size={14} />{only ? t("Show all suppliers") : `${t("Compare selected")} (${picked.size})`}</button>
    {picked.size > 0 && <button type="button" className="subtle sm" onClick={() => { setPicked(new Set()); setOnly(false); }}>{t("Clear selection")}</button>}
    <ColumnPicker cols={all} hidden={hidden} setHidden={setHidden} /></>;
  return (
    <section className="x-card cb cb4" id="waterfall" aria-labelledby="cb-h">
      <header className="cb-head">
        <div className="u-min0"><h2 id="cb-h">{t("Bid comparison")}</h2>
          <p>{t("Every bid on the same basis. Sort any column, filter, tick suppliers to compare only them, and choose the columns you need. Best values are highlighted.")}</p></div>
        <span className={`chip nodot ${conf.tone}`}>{t("Confidence")}: {t(conf.label)}</span>
      </header>
      <DataTable rows={shown} rowKey={(r) => r.v.vendor} columns={all.filter((c) => !hidden.includes(c.key))} searchText={(r) => r.v.vendor}
        searchPlaceholder={t("Search supplier")} facets={facets(t)} initialSort={{ key: "rank", dir: "asc" }} pageSize={PAGE} noun={t("bids")}
        expand={(r) => <RowDetail r={r} open={open} />} initialOpen={rec} rowClass={(r) => (r.rec ? "cb4-recrow" : "")} toolbar={toolbar} exportName="bid-comparison" />
    </section>);
}
