"use client";
/** Console lists paged on the server: the page/filter state, a plain table, a debounced search box and a CSV link. */
import { ReactNode, useEffect, useState } from "react";
import { useLoad } from "@/lib/app";
import { Pager } from "../table";
import { adminApi } from "./common";

export interface PageOf<T> { total: number; page: number; page_size: number; items: T[] }
export type Filters = Record<string, string>;

const DEFAULT_SIZE = 25;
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
  return <input type="search" className="admin-search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={placeholder} aria-label={placeholder} />;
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
