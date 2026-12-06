"use client";
/** Small, dependency-free charts. Status colours are reserved for state and always travel with a label (dataviz rules);
 *  a single series takes the accent and needs no legend. Every chart has a hover/focus tooltip and a text alternative. */
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useApp } from "@/lib/app";

/** A number that counts up from 0 when it appears (instant under reduced motion). */
export function CountUp({ value, ms = 700 }: { value: number; ms?: number }) {
  const [n, setN] = useState(0);
  const from = useRef(0);
  useEffect(() => {
    const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches || document.documentElement.dataset.motion === "reduced" || value === 0;
    const start = performance.now(), a = from.current;
    let raf = 0;
    const step = (now: number) => {
      const k = reduced ? 1 : Math.min(1, (now - start) / ms), e = 1 - Math.pow(1 - k, 3);
      setN(Math.round(a + (value - a) * e));
      if (k < 1) raf = requestAnimationFrame(step); else from.current = value;
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [value, ms]);
  return <>{n.toLocaleString()}</>;
}

interface TableRow { key: string; label: string; value: number | string }

/** The same numbers as the chart, as a small table behind a disclosure (WCAG 2.2: charts have a text alternative). */
export function ChartTable({ caption, rows, valueHead }: { caption: string; rows: TableRow[]; valueHead?: string }) {
  const { t } = useApp();
  return (
    <details className="chart-table">
      <summary>{t("Show as table")}</summary>
      <table>
        <caption className="sr-only">{caption}</caption>
        <thead><tr><th scope="col">{t("Category")}</th><th scope="col" className="num">{valueHead || t("Value")}</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.key}><th scope="row">{r.label}</th><td className="num">{r.value}</td></tr>)}</tbody>
      </table>
    </details>
  );
}

export interface Segment { key: string; label: string; value: number; color: string; href?: string }

/** One horizontal bar split into parts (a distribution), with a legend that carries label and count. */
export function StatusBar({ parts, label }: { parts: Segment[]; label: string }) {
  const total = parts.reduce((s, p) => s + p.value, 0);
  const shown = parts.filter((p) => p.value > 0);
  return (
    <figure className="u-m0">
      <div className="sbar" role="img" aria-label={`${label}: ${parts.map((p) => `${p.label} ${p.value}`).join(", ")}`}>
        {total === 0 ? <span className="sbar-empty" /> :
          shown.map((p, i) => <span key={p.key} title={`${p.label}: ${p.value} (${Math.round((p.value / total) * 100)}%)`}
            style={{ width: `${(p.value / total) * 100}%`, background: p.color, animationDelay: `${i * 80}ms` }} />)}
      </div>
      <ul className="legend">{parts.map((p) => (
        <li key={p.key}><span className="sw" style={{ background: p.color }} aria-hidden="true" />
          {p.href ? <Link href={p.href}>{p.label}</Link> : <span>{p.label}</span>}<b>{p.value}</b></li>))}</ul>
      <ChartTable caption={label} rows={parts} />
    </figure>
  );
}

export interface Bar { key: string; label: string; value: number; tip: string }

/** Columns for a count over time (one series, accent colour). Each column shows its value; hover or focus shows the detail. */
export function Columns({ bars, label }: { bars: Bar[]; label: string }) {
  const max = Math.max(1, ...bars.map((b) => b.value));
  return (
    <figure className="u-m0" aria-label={label}>
      <div className="cols">
        {bars.map((b, i) => (
          <div key={b.key} className={`c ${b.value === 0 ? "zero" : ""}`} tabIndex={0} aria-label={b.tip}>
            {b.value > 0 && <span className="v">{b.value}</span>}
            <span className="b" style={{ height: `${Math.max(2, (b.value / max) * 82)}%`, animationDelay: `${i * 45}ms` }} />
            <span className="tip" role="tooltip">{b.tip}</span>
          </div>))}
      </div>
      <div className="xlab" aria-hidden="true">{bars.map((b) => <span key={b.key}>{b.label}</span>)}</div>
      <ChartTable caption={label} rows={bars} />
    </figure>
  );
}

/** A progress ring with the figure in the middle. */
export function Ring({ value, size = 56, stroke = 6, label, color }: { value: number; size?: number; stroke?: number; label?: string; color?: string }) {
  const r = (size - stroke) / 2;
  const v = Math.max(0, Math.min(1, value));
  return (
    <span className="ring-wrap" role="img" aria-label={label || `${Math.round(v * 100)}%`}>
      <svg className="ring" width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden="true">
        <circle className="trk" cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth={stroke} />
        <circle className="val" cx={size / 2} cy={size / 2} r={r} fill="none" strokeWidth={stroke} pathLength={100}
          strokeDasharray="100" strokeDashoffset={100 - v * 100} style={color ? { stroke: color } : undefined} />
      </svg>
      <span className={`lbl ${size < 50 ? "sm" : ""}`}>{Math.round(v * 100)}%</span>
    </span>
  );
}

/** Status colour for a chance of arriving late (always shown next to the number, never alone). */
export const riskColor = (p: number): string => (p >= 0.6 ? "var(--bad)" : p >= 0.3 ? "var(--c-amber)" : "var(--primary)");

/** A thin horizontal meter with its percentage: for a single proportion inside a table cell. */
export function Meter({ value, color, label }: { value: number; color?: string; label?: string }) {
  const v = Math.max(0, Math.min(1, value));
  return (
    <span className="meter" role="img" aria-label={label || `${Math.round(v * 100)}%`}>
      <span className="track"><span style={{ width: `${Math.max(2, v * 100)}%`, background: color || "var(--primary)" }} /></span>
      <b>{Math.round(v * 100)}%</b>
    </span>
  );
}

/** A donut of a distribution, the total in the middle, with a labelled legend (status colours never stand alone). */
export function Donut({ parts, center, sub, label, size = 132 }: { parts: Segment[]; center: string | number; sub?: string; label: string; size?: number }) {
  const total = parts.reduce((s, p) => s + p.value, 0);
  const stroke = 16, r = (size - stroke) / 2;
  let acc = 0;
  return (
    <div className="donut-wrap">
      <span className="donut" role="img" aria-label={`${label}: ${parts.map((p) => `${p.label} ${p.value}`).join(", ")}`} style={{ width: size, height: size }}>
        <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-hidden="true">
          <circle cx={size / 2} cy={size / 2} r={r} fill="none" stroke="var(--panel-3)" strokeWidth={stroke} />
          {total > 0 && parts.filter((p) => p.value > 0).map((p) => {
            const len = (p.value / total) * 100, gap = parts.filter((x) => x.value > 0).length > 1 ? 1.2 : 0;
            const el = <circle key={p.key} cx={size / 2} cy={size / 2} r={r} fill="none" stroke={p.color} strokeWidth={stroke} pathLength={100}
              strokeDasharray={`${Math.max(0, len - gap)} ${100 - Math.max(0, len - gap)}`} strokeDashoffset={-acc} transform={`rotate(-90 ${size / 2} ${size / 2})`} />;
            acc += len;
            return el;
          })}
        </svg>
        <span className="donut-c"><b>{center}</b>{sub && <small>{sub}</small>}</span>
      </span>
      <ul className="legend vertical">{parts.map((p) => (
        <li key={p.key}><span className="sw" style={{ background: p.color }} aria-hidden="true" />
          {p.href ? <Link href={p.href}>{p.label}</Link> : <span>{p.label}</span>}<b>{p.value}</b></li>))}</ul>
      <ChartTable caption={label} rows={parts} />
    </div>
  );
}
