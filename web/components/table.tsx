"use client";
/** Scalable lists: a typed DataTable (search, column filters, quick filters, sort, expandable rows, pages with
 *  10/20/50/100/custom rows, CSV export), a Pager for card lists, a segmented control and a search field. */
import { Fragment, ReactNode, useMemo, useState } from "react";
import { useApp } from "@/lib/app";
import { Icon } from "./icons";
import { Empty, Tip } from "./ui";

export interface Column<T> {
  key: string;
  header: ReactNode;
  cell: (row: T, q: string) => ReactNode;
  /** Value used to sort; a column without it is not sortable. */
  sort?: (row: T) => string | number | null | undefined;
  /** Plain text for CSV export; defaults to the sort value. */
  text?: (row: T) => string;
  /** Turns on a drop-down filter for this column; returns the row's value in plain words. */
  filter?: (row: T) => string;
  /** Explains the column header. */
  tip?: string;
  align?: "left" | "right";
  width?: number | string;
}

export interface Facet<T> { key: string; label: string; test: (row: T) => boolean }

interface DataTableProps<T> {
  rows: T[];
  columns: Column<T>[];
  rowKey: (row: T) => string;
  /** Text searched by the search box; omit to hide it. */
  searchText?: (row: T) => string;
  searchPlaceholder?: string;
  facets?: Facet<T>[];
  initialSort?: { key: string; dir: "asc" | "desc" };
  /** Facet selected on first render (e.g. from a link like /items/?risk=late). */
  initialFacet?: string;
  pageSize?: number;
  /** Detail shown under a row when it is clicked: a short summary and a link to the full record. */
  expand?: (row: T) => ReactNode;
  onRowClick?: (row: T) => void;
  /** Extra class for a row (e.g. to highlight the recommended one). */
  rowClass?: (row: T) => string;
  /** Key of the row shown expanded on first render. */
  initialOpen?: string;
  /** File name for "Export CSV"; omit to hide the button. */
  exportName?: string;
  toolbar?: ReactNode;
  empty?: ReactNode;
  noun?: string;
}

const SIZES = [5, 10, 20, 50, 100];

/** Highlights the search words inside a cell's text. */
export function Hi({ text, q }: { text: string | null | undefined; q: string }) {
  const s = text ?? "";
  if (!q) return <>{s}</>;
  const i = s.toLowerCase().indexOf(q.toLowerCase());
  if (i < 0) return <>{s}</>;
  return <>{s.slice(0, i)}<mark>{s.slice(i, i + q.length)}</mark>{s.slice(i + q.length)}</>;
}

/** Page numbers with the current page centred and gaps elided: 1 … 4 5 [6] 7 8 … 20. */
function pageList(cur: number, total: number): (number | "…")[] {
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1);
  const out: (number | "…")[] = [1];
  const lo = Math.max(2, cur - 1), hi = Math.min(total - 1, cur + 1);
  if (lo > 2) out.push("…");
  for (let i = lo; i <= hi; i++) out.push(i);
  if (hi < total - 1) out.push("…");
  out.push(total);
  return out;
}

interface PagerProps { page: number; pages: number; total: number; size: number; onPage: (p: number) => void; onSize?: (s: number) => void; noun?: string }

/** "Showing 1–10 of 38", rows per page (10, 20, 50, 100 or a custom number) and page buttons. */
export function Pager({ page, pages, total, size, onPage, onSize, noun }: PagerProps) {
  const { t } = useApp();
  const [custom, setCustom] = useState(false);
  if (total === 0) return null;
  const from = (page - 1) * size + 1, to = Math.min(total, page * size);
  const isCustom = custom || !SIZES.includes(size);
  return (
    <nav className="pager" aria-label={t("Pagination")}>
      <span>{t("Showing")} <b>{from}–{to}</b> {t("of")} <b>{total}</b> {noun ? t(noun) : ""}</span>
      <span className="grow" />
      {onSize && <label className="pager-size">{t("Rows per page")}
        <select value={isCustom ? "custom" : size} aria-label={t("Rows per page")} onChange={(e) => {
          if (e.target.value === "custom") { setCustom(true); return; }
          setCustom(false); onSize(+e.target.value);
        }}>{SIZES.map((s) => <option key={s} value={s}>{s}</option>)}<option value="custom">{t("Custom…")}</option></select>
        {isCustom && <input type="number" min={1} max={500} defaultValue={SIZES.includes(size) ? 25 : size} aria-label={t("Custom rows per page")}
          onKeyDown={(e) => { if (e.key === "Enter") { const v = Math.min(500, Math.max(1, +(e.target as HTMLInputElement).value || 10)); onSize(v); } }}
          onBlur={(e) => { const v = Math.min(500, Math.max(1, +e.target.value || 10)); onSize(v); }} />}</label>}
      {pages > 1 && <div className="pages">
        <button onClick={() => onPage(page - 1)} disabled={page <= 1} aria-label={t("Previous page")}><Icon name="chevronLeft" size={14} /></button>
        {pageList(page, pages).map((p, i) => p === "…" ? <span key={`e${i}`} aria-hidden="true">…</span> :
          <button key={p} onClick={() => onPage(p)} aria-current={p === page ? "page" : undefined} aria-label={`${t("Page")} ${p}`}>{p}</button>)}
        <button onClick={() => onPage(page + 1)} disabled={page >= pages} aria-label={t("Next page")}><Icon name="chevronRight" size={14} /></button></div>}
    </nav>
  );
}

/** Client-side pages over a list. Change `resetKey` (e.g. the active tab) to jump back to page 1. */
export function usePaged<T>(rows: T[], size = 10, noun?: string, resetKey?: string): { slice: T[]; pager: ReactNode } {
  const [page, setPage] = useState(1);
  const [sz, setSz] = useState(size);
  const pages = Math.max(1, Math.ceil(rows.length / sz));
  const [seenKey, setSeenKey] = useState(resetKey);
  if (seenKey !== resetKey) { setSeenKey(resetKey); setPage(1); }
  const cur = Math.min(page, pages);
  const slice = rows.slice((cur - 1) * sz, cur * sz);
  const go = (p: number) => { setPage(Math.min(Math.max(1, p), pages)); };
  return { slice, pager: <Pager page={cur} pages={pages} total={rows.length} size={sz} onPage={go} onSize={(s) => { setSz(s); setPage(1); }} noun={noun} /> };
}

interface SegProps<K extends string> { value: K; onChange: (k: K) => void; items: { key: K; label: ReactNode; count?: number }[]; label: string }

export function Seg<K extends string>({ value, onChange, items, label }: SegProps<K>) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {items.map((it) => <button key={it.key} type="button" aria-pressed={value === it.key} onClick={() => onChange(it.key)}>
        {it.label}{it.count != null && <span className="n">{it.count}</span>}</button>)}
    </div>
  );
}

export function SearchField({ value, onChange, placeholder, label }: { value: string; onChange: (v: string) => void; placeholder: string; label?: string }) {
  return (
    <div className="field"><Icon name="search" size={15} />
      <input type="search" value={value} onChange={(e) => onChange(e.target.value)} placeholder={placeholder} aria-label={label || placeholder} /></div>
  );
}

/** Quotes a CSV cell and defuses spreadsheet formulas (=, +, -, @) in text that came from vendors or agents. */
const csvCell = (raw: string) => { const v = /^[=+\-@\t\r]/.test(raw) ? `'${raw}` : raw; return /[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v; };

function exportCsv<T>(name: string, rows: T[], cols: Column<T>[]): void {
  const usable = cols.filter((c) => typeof c.header === "string" || c.text || c.sort);
  const head = usable.map((c) => csvCell(typeof c.header === "string" ? c.header : c.key)).join(",");
  const body = rows.map((r) => usable.map((c) => csvCell(String(c.text ? c.text(r) : c.sort ? c.sort(r) ?? "" : c.filter ? c.filter(r) : ""))).join(",")).join("\n");
  const url = URL.createObjectURL(new Blob([`${head}\n${body}`], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url; a.download = `${name}.csv`; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

type SortState = { key: string; dir: "asc" | "desc" } | null;

/** Rows ordered by a column's sort value; empty values always go last. */
function sortRows<T>(rows: T[], col: Column<T> | undefined, sort: SortState): T[] {
  const sortOf = col?.sort;
  if (!sortOf || !sort) return rows;
  const dir = sort.dir === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const x = sortOf(a), y = sortOf(b);
    if (x == null || x === "") return 1;
    if (y == null || y === "") return -1;
    return (typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true })) * dir;
  });
}

const headerText = <T,>(c: Column<T>): string => (typeof c.header === "string" ? c.header : c.key);

/** Search, quick filter, column filters and sort: the state and the resulting rows. */
function useTableRows<T>(p: DataTableProps<T>) {
  const defaultFacet = p.initialFacet && p.facets?.some((f) => f.key === p.initialFacet) ? p.initialFacet : "all";
  const [q, setQ] = useState("");
  const [facet, setFacet] = useState(defaultFacet);
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [sort, setSort] = useState<SortState>(p.initialSort || null);
  const needle = q.trim().toLowerCase();
  const filterCols = useMemo(() => p.columns.filter((c) => c.filter), [p.columns]);
  const options = useMemo(() => Object.fromEntries(filterCols.map((c) => [c.key, Array.from(new Set(p.rows.map((r) => c.filter?.(r) ?? "").filter(Boolean))).sort()])),
    [p.rows, filterCols]);
  const counts = useMemo(() => Object.fromEntries((p.facets || []).map((f) => [f.key, p.rows.filter(f.test).length])), [p.rows, p.facets]);
  const filtered = useMemo(() => {
    const f = p.facets?.find((x) => x.key === facet);
    let rs = f ? p.rows.filter(f.test) : p.rows;
    for (const c of filterCols) { const v = filters[c.key]; if (v) rs = rs.filter((r) => c.filter?.(r) === v); }
    const searchOf = p.searchText;
    if (needle && searchOf) rs = rs.filter((r) => searchOf(r).toLowerCase().includes(needle));
    return sortRows(rs, sort ? p.columns.find((c) => c.key === sort.key) : undefined, sort);
  }, [p.rows, p.facets, p.columns, p.searchText, facet, needle, sort, filters, filterCols]);
  const active = Object.values(filters).filter(Boolean).length + (facet !== defaultFacet ? 1 : 0) + (needle ? 1 : 0);
  const toggleSort = (key: string) => setSort((s) => (s?.key !== key ? { key, dir: "asc" } : s.dir === "asc" ? { key, dir: "desc" } : null));
  const clear = () => { setQ(""); setFacet(defaultFacet); setFilters({}); };
  return { q, setQ, needle, facet, setFacet, filters, setFilters, sort, toggleSort, filterCols, options, counts, filtered, active, clear };
}

type TableRows<T> = ReturnType<typeof useTableRows<T>>;

function TableToolbar<T>({ p, s }: { p: DataTableProps<T>; s: TableRows<T> }) {
  const { t } = useApp();
  if (!(p.searchText || p.facets || p.toolbar || p.exportName || s.filterCols.length > 0)) return null;
  return (
    <div className="toolbar">
      {p.searchText && <SearchField value={s.q} onChange={s.setQ} placeholder={p.searchPlaceholder || t("Search…")} />}
      {p.facets && <Seg label={t("Quick filter")} value={s.facet} onChange={s.setFacet}
        items={[{ key: "all", label: t("All"), count: p.rows.length }, ...p.facets.map((f) => ({ key: f.key, label: t(f.label), count: s.counts[f.key] }))]} />}
      {s.filterCols.map((c) => (
        <label key={c.key} className="filter-pick"><span>{headerText(c)}</span>
          <select value={s.filters[c.key] || ""} onChange={(e) => s.setFilters({ ...s.filters, [c.key]: e.target.value })} aria-label={`${t("Filter by")} ${headerText(c)}`}>
            <option value="">{t("All")}</option>{s.options[c.key].map((o: string) => <option key={o} value={o}>{o}</option>)}</select></label>))}
      {s.active > 0 && <button type="button" className="subtle sm" onClick={s.clear}><Icon name="close" size={13} />{t("Clear filters")}</button>}
      <span className="grow" />
      {p.toolbar}
      {p.exportName && <button className="ghost sm" type="button" onClick={() => exportCsv(p.exportName ?? "export", s.filtered, p.columns)} disabled={!s.filtered.length}>
        <Icon name="download" size={14} />{t("Export CSV")}</button>}
    </div>
  );
}

function SortHeader<T>({ c, sort, onSort }: { c: Column<T>; sort: SortState; onSort: (key: string) => void }) {
  const on = sort?.key === c.key;
  const arrow = on ? (sort?.dir === "asc" ? "↑" : "↓") : "↕";
  return (
    <th className={`${c.sort ? "sortable" : ""} ${c.align === "right" ? "num" : ""}`} style={c.width ? { width: c.width } : undefined}
      aria-sort={on ? (sort?.dir === "asc" ? "ascending" : "descending") : c.sort ? "none" : undefined}
      onClick={c.sort ? () => onSort(c.key) : undefined} tabIndex={c.sort ? 0 : undefined}
      onKeyDown={c.sort ? (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSort(c.key); } } : undefined}>
      <span className="th-in">{c.header}{c.tip && <Tip text={c.tip} />}{c.sort && <span className="sort" aria-hidden="true">{arrow}</span>}</span></th>
  );
}

interface RowProps<T> { p: DataTableProps<T>; r: T; needle: string; isOpen: boolean; toggle: (r: T) => void }

function TableRow<T>({ p, r, needle, isOpen, toggle }: RowProps<T>) {
  const { t } = useApp();
  const clickable = !!(p.expand || p.onRowClick);
  return (
    <Fragment>
      <tr className={`${clickable ? "clickable" : ""} ${isOpen ? "open" : ""} ${p.rowClass?.(r) ?? ""}`}
        onClick={clickable ? (e) => { if (!(e.target as HTMLElement).closest("a,button,input,select,label")) toggle(r); } : undefined}>
        {p.expand && <td className="exp"><button type="button" className="icon sm" aria-label={isOpen ? t("Hide details") : t("Show details")} aria-expanded={isOpen} onClick={() => toggle(r)}>
          <Icon name={isOpen ? "chevronDown" : "chevronRight"} size={15} /></button></td>}
        {p.columns.map((c) => <td key={c.key} className={c.align === "right" ? "num" : ""}>{c.cell(r, needle)}</td>)}</tr>
      {isOpen && p.expand && <tr className="detail-row"><td colSpan={p.columns.length + 1}><div className="row-detail">{p.expand(r)}</div></td></tr>}
    </Fragment>
  );
}

export function DataTable<T>(p: DataTableProps<T>) {
  const { t } = useApp();
  const s = useTableRows(p);
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(p.pageSize || 10);
  const [open, setOpen] = useState<string | null>(p.initialOpen ?? null);
  const resetKey = JSON.stringify([s.needle, s.facet, size, s.filters]);
  const [seenKey, setSeenKey] = useState(resetKey);
  if (seenKey !== resetKey) { setSeenKey(resetKey); setPage(1); }
  const pages = Math.max(1, Math.ceil(s.filtered.length / size));
  const cur = Math.min(page, pages);
  const slice = s.filtered.slice((cur - 1) * size, cur * size);
  const toggle = (r: T) => {
    if (p.expand) { const k = p.rowKey(r); setOpen((o) => (o === k ? null : k)); } else p.onRowClick?.(r);
  };
  return (
    <div className="dt-wrap">
      <TableToolbar p={p} s={s} />
      <div className="tablewrap" tabIndex={0}>
        <table className="dt">
          <thead><tr>{p.expand && <th className="u-w-36" aria-label={t("Expand")} />}{p.columns.map((c) => <SortHeader key={c.key} c={c} sort={s.sort} onSort={s.toggleSort} />)}</tr></thead>
          <tbody>{slice.map((r) => <TableRow key={p.rowKey(r)} p={p} r={r} needle={s.needle} isOpen={open === p.rowKey(r)} toggle={toggle} />)}</tbody>
        </table>
      </div>
      {!s.filtered.length && (p.empty && !s.active ? p.empty : <Empty icon="search" tone="grey" title={s.active ? t("Nothing matches these filters.") : t("Nothing here yet.")}
        action={s.active ? <button className="ghost sm" onClick={s.clear}>{t("Clear filters")}</button> : undefined} />)}
      <Pager page={cur} pages={pages} total={s.filtered.length} size={size} noun={p.noun} onPage={(n) => setPage(Math.min(Math.max(1, n), pages))} onSize={(n) => setSize(n)} />
    </div>
  );
}
