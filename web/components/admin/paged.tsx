"use client";
/** Console lists, 10 rows a page everywhere: server paging (useServerPage) for lists that grow, browser paging
 *  (useClientPage) for short ones; a plain table, a labelled debounced search box, filters and a CSV link. */
import { ReactNode, useEffect, useState } from "react";
import { Icon } from "../icons";
import { useLoad } from "@/lib/app";
import { Pager } from "../table";
import { adminApi } from "./common";

export interface PageOf<T> { total: number; page: number; page_size: number; items: T[] }
export type Filters = Record<string, string>;

export const DEFAULT_SIZE = 10;
const SEARCH_DELAY_MS = 300;

/** Query string from the filters that are set (empty ones are left out). */
export const queryOf = (f: Filters): string => new URLSearchParams(Object.entries(f).filter(([, v]) => v !== "")).toString();

/** One page of `path`; any filter change goes back to page 1. */
export function useServerPage<R extends PageOf<unknown>>(path: string, filters: Filters) {
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(DEFAULT_SIZE);
  const key = queryOf(filters);
  const [seen, setSeen] = useState(key);
  if (seen !== key) { setSeen(key); setPage(1); }
  const [data, err, reload] = useLoad(() => adminApi<R>(`${path}?${queryOf({ ...filters, page: String(page), page_size: String(size) })}`), [path, key, page, size]);
  const pager = data ? <Pager page={data.page} pages={Math.max(1, Math.ceil(data.total / data.page_size))} total={data.total} size={data.page_size}
    onPage={setPage} onSize={(s) => { setSize(s); setPage(1); }} /> : null;
  return { data, err, reload, pager };
}

/** A search box that reports its text after the person stops typing. */
export function SearchBox({ onSearch, placeholder }: { onSearch: (q: string) => void; placeholder: string }) {
  const [q, setQ] = useState("");
  useEffect(() => { const h = setTimeout(() => onSearch(q.trim()), SEARCH_DELAY_MS); return () => clearTimeout(h); }, [q, onSearch]);
  return (<label className="admin-pick admin-search-box"><span>Search</span><span className="admin-search-in"><Icon name="search" size={15} aria-hidden="true" />
    <input type="search" className="admin-search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={placeholder} aria-label={placeholder} /></span></label>);
}

/** One page of a list already in the browser, with the same pager (10 a page, any size, previous/next). */
export function useClientPage<T>(rows: T[], initial = DEFAULT_SIZE) {
  const [page, setPage] = useState(1);
  const [size, setSize] = useState(initial);
  const pages = Math.max(1, Math.ceil(rows.length / size));
  const at = Math.min(page, pages);
  const pager = <Pager page={at} pages={pages} total={rows.length} size={size} onPage={setPage} onSize={(n) => { setSize(n); setPage(1); }} />;
  return { rows: rows.slice((at - 1) * size, at * size), pager, page: at, setPage };
}

/** The table for a server-paged list, or "Loading…" / the error in plain words. */
export function ServerList<T>({ data, err, cols, rowKey, empty, pager }: { data: PageOf<T> | undefined; err: unknown; cols: Col<T>[]; rowKey: (r: T) => string; empty: string; pager: ReactNode }) {
  if (err) return <p className="err" role="alert">Could not load this list. {err instanceof Error ? err.message : ""}</p>;
  if (!data) return <p className="muted">Loading…</p>;
  return <><PagedTable rows={data.items} cols={cols} rowKey={rowKey} empty={empty} />{pager}</>;
}

export function Pick({ label, value, options, onChange }: { label: string; value: string; options: [string, string][]; onChange: (v: string) => void }) {
  return (<label className="admin-pick"><span>{label}</span>
    <select value={value} onChange={(e) => onChange(e.target.value)} aria-label={label}>{options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>);
}

export function ExportLink({ path, filters }: { path: string; filters: Filters }) {
  return <a className="btn sm ghost" href={`/api/v1/admin${path}?${queryOf(filters)}`} download>Export CSV</a>;
}

/** [header, cell, class] for one column. */
export type Col<T> = [string, (row: T) => ReactNode, string?];

export function PagedTable<T>({ rows, cols, rowKey, empty }: { rows: T[]; cols: Col<T>[]; rowKey: (r: T) => string; empty: string }) {
  return (<div className="admin-tablewrap"><table className="admin-table">
    <thead><tr>{cols.map(([h, , c]) => <th key={h} className={c}>{h}</th>)}</tr></thead>
    <tbody>{rows.map((r) => <tr key={rowKey(r)}>{cols.map(([h, cell, c]) => <td key={h} className={c}>{cell(r)}</td>)}</tr>)}
      {!rows.length && <tr><td colSpan={cols.length} className="muted">{empty}</td></tr>}</tbody></table></div>);
}

/** Short local date and time for a server timestamp. */
export const when = (iso: string | null | undefined): string => (iso ? new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "");

export type SortDir = "asc" | "desc";
type Cmp<T> = Record<string, (r: T) => string | number>;

/** Client-side sorting for a list already in the browser: click a header to sort, click again to reverse. */
export function useSort<T>(rows: T[], keys: Cmp<T>, initial?: [string, SortDir]) {
  const [sort, setSort] = useState<[string, SortDir] | undefined>(initial);
  const sorted = !sort ? rows : [...rows].sort((a, b) => {
    const x = keys[sort[0]](a), y = keys[sort[0]](b);
    const c = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
    return sort[1] === "asc" ? c : -c;
  });
  const toggle = (k: string) => setSort(([c, d] = ["", "asc"]) => [k, c === k && d === "asc" ? "desc" : "asc"]);
  const Th = ({ k, children, cls }: { k: string; children: ReactNode; cls?: string }) => (
    <th className={cls} aria-sort={sort?.[0] === k ? (sort[1] === "asc" ? "ascending" : "descending") : "none"}>
      <button type="button" className="adm-sort" onClick={() => toggle(k)}>{children}{sort?.[0] === k ? (sort[1] === "asc" ? " ▲" : " ▼") : ""}</button></th>);
  return { rows: sorted, Th };
}
