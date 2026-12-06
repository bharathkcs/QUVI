"use client";
/** The redesigned building blocks shared by every page:
 *  - KpiStrip: one card with the page's headline numbers side by side (same size everywhere).
 *  - Section: a card with a fixed header, at most `limit` rows, and a "View all" link to the full list.
 *  - Badge: a monochrome status label (critical = solid, needs attention = outlined, fine = light).
 *  - DetailScope: anything inside that "opens details" shows them inline, full width, right below, never in a side panel.
 *  - LineTabs: large underline tabs that are easy to read and click. */
import Link from "next/link";
import { KeyboardEvent, ReactNode, useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { AppContext, useApp } from "@/lib/app";
import { Icon, IconName } from "./icons";

// ------------------------------------------------------------------ status badge
export type BadgeTone = "crit" | "attn" | "ok" | "neutral";

/** Maps the older tone names (bad, warn, ok, info, grey, accent) onto the three monochrome weights. */
export const toneOf = (tone?: string): BadgeTone =>
  tone === "bad" ? "crit" : tone === "warn" ? "attn" : tone === "ok" ? "ok" : "neutral";

const BADGE_ICON: Record<BadgeTone, IconName | null> = { crit: "alert", attn: "clock", ok: "check", neutral: null };

export function Badge({ tone = "neutral", children }: { tone?: BadgeTone; children: ReactNode }) {
  const icon = BADGE_ICON[tone];
  return <span className={`x-badge ${tone}`}>{icon && <Icon name={icon} size={12} strokeWidth={2.2} />}{children}</span>;
}

// ------------------------------------------------------------------ KPI strip
export interface Kpi { label: string; value: ReactNode; hint?: ReactNode; href?: string; strong?: boolean }

export function KpiStrip({ items, label }: { items: Kpi[]; label: string }) {
  return (
    <section className="x-kpis" aria-label={label} style={{ ["--kpi-n" as string]: items.length }}>
      {items.map((k) => {
        const body = (<>
          <span className="x-kpi-l">{k.label}</span>
          <span className={`x-kpi-v ${k.strong ? "strong" : ""}`}>{k.value}</span>
          {k.hint != null && <span className="x-kpi-h">{k.hint}</span>}
        </>);
        return k.href ? <Link key={k.label} href={k.href} className="x-kpi link">{body}</Link> : <div key={k.label} className="x-kpi">{body}</div>;
      })}
    </section>);
}

// ------------------------------------------------------------------ page header
export function PageTitle({ title, sub, actions, crumbs }: { title: ReactNode; sub?: ReactNode; actions?: ReactNode; crumbs?: { href: string; label: string }[] }) {
  return (
    <header className="x-head">
      {crumbs && <nav className="x-crumbs" aria-label="Breadcrumb">{crumbs.map((c) => (
        <span key={c.href}><Link href={c.href}>{c.label}</Link><Icon name="chevronRight" size={12} /></span>))}</nav>}
      <div className="x-head-row">
        <div className="u-min0"><h1>{title}</h1>{sub && <p className="x-sub">{sub}</p>}</div>
        {actions && <div className="x-actions">{actions}</div>}
      </div>
    </header>);
}

// ------------------------------------------------------------------ section card with a row limit
interface SectionProps {
  title: ReactNode;
  /** How many items exist in total (shown next to the title and in "View all"). */
  total?: number;
  /** Where "View all" goes: the exact page that lists every item. */
  href?: string;
  viewLabel?: string;
  extra?: ReactNode;
  children: ReactNode;
  id?: string;
  className?: string;
}

export function Section({ title, total, href, viewLabel, extra, children, id, className = "" }: SectionProps) {
  const { t } = useApp();
  const hid = useId();
  return (
    <section id={id} className={`x-card ${className}`} aria-labelledby={hid}>
      <header className="x-card-h">
        <h2 id={hid}>{title}</h2>
        {total != null && <span className="x-count">{total}</span>}
        <span className="grow" />
        {extra}
      </header>
      <DetailScope><div className="x-card-b">{children}</div></DetailScope>
      {href && <footer className="x-card-f"><Link href={href}>{viewLabel || `${t("View all")}${total != null ? ` (${total})` : ""}`}<Icon name="arrowRight" size={14} /></Link></footer>}
    </section>);
}

// ------------------------------------------------------------------ inline details (replaces the side drawer)
interface Detail { title: string; body: ReactNode }

/** Re-provides the app context so that `drawer(title, body)` called by anything inside opens the details inline,
 *  full width, directly under this scope's content, and scrolls them into view. Nested scopes: the nearest wins. */
export function DetailScope({ children }: { children: ReactNode }) {
  const app = useApp();
  const { t } = app;
  const [d, setD] = useState<Detail | null>(null);
  const ref = useRef<HTMLDivElement>(null);
  const drawer = useCallback((title: string, body: ReactNode) => setD({ title, body }), []);
  useEffect(() => {
    if (!d) return;
    ref.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
    const esc = (e: globalThis.KeyboardEvent) => { if (e.key === "Escape") setD(null); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [d]);
  const value = useMemo(() => ({ ...app, drawer, drawerOpen: app.drawerOpen || !!d }), [app, drawer, d]);
  return (
    <AppContext.Provider value={value}>
      {children}
      {d && <div ref={ref} id="drawer" className="x-detail" role="region" aria-label={d.title}>
        <div className="x-detail-h"><b>{d.title}</b><span className="grow" />
          <button type="button" className="ghost sm" onClick={() => setD(null)}><Icon name="close" size={14} />{t("Close")}</button></div>
        <div className="x-detail-b">{d.body}</div>
      </div>}
    </AppContext.Provider>);
}

// ------------------------------------------------------------------ large underline tabs
export interface LineTab { key: string; label: string; icon?: IconName; count?: number; alert?: boolean }

interface LineTabsProps { tabs: LineTab[]; cur: string; onPick: (k: string) => void; label: string; idPrefix?: string;
  /** False when the tabs filter a list below instead of switching between tab panels (no aria-controls then). */
  panels?: boolean }

export function LineTabs({ tabs, cur, onPick, label, idPrefix = "tab", panels = true }: LineTabsProps) {
  const move = (e: KeyboardEvent<HTMLDivElement>) => {
    const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!d) return;
    e.preventDefault();
    const i = tabs.findIndex((x) => x.key === cur);
    const next = tabs[(i + d + tabs.length) % tabs.length].key;
    onPick(next);
    document.getElementById(`${idPrefix}-${next}`)?.focus();
  };
  return (
    <div className="x-tabs" role="tablist" aria-label={label} onKeyDown={move}>
      {tabs.map((x) => (
        <button key={x.key} type="button" role="tab" id={`${idPrefix}-${x.key}`} aria-selected={cur === x.key} aria-controls={panels && cur === x.key ? `${idPrefix}panel-${x.key}` : undefined}
          tabIndex={cur === x.key ? 0 : -1} className={cur === x.key ? "on" : ""} onClick={() => onPick(x.key)}>
          {x.icon && <Icon name={x.icon} size={16} />}<span>{x.label}</span>
          {x.count != null && x.count > 0 && <span className={`x-tab-n ${x.alert ? "alert" : ""}`}>{x.count}</span>}
        </button>))}
    </div>);
}

// ------------------------------------------------------------------ "nothing here" line inside a section
export function NoneRow({ text }: { text: string }) {
  return <div className="x-none"><Icon name="check" size={14} />{text}</div>;
}

// ------------------------------------------------------------------ QUVI brand
/** The product name, its meaning and the one-line promise, used wherever the brand is written out. */
export const BRAND = {
  name: "QUVI",
  meaning: "Quality · Unified · Vendor · Intelligence",
  promise: "AI-powered procurement & supply-chain intelligence",
} as const;

const LOGO_FILE = { full: "/brand/quvi-logo.png", wordmark: "/brand/quvi-wordmark.png", icon: "/brand/quvi-icon-64.png" } as const;

/** The QUVI logo: `full` (with "AI agent for supply chain"), `wordmark` (QUVI with its swoosh) or the round `icon`.
 *  Plain <img> on purpose: the app is a static export, so there is no image optimiser to route through. */
export function BrandLogo({ kind, className = "" }: { kind: keyof typeof LOGO_FILE; className?: string }) {
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={LOGO_FILE[kind]} alt={BRAND.name} className={`quvi-${kind} ${className}`} decoding="async" />;
}
