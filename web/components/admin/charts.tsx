/** Console charts: small, dependency-free SVG and CSS. Colours come from the --c-* tokens (green is kept for "ok"). */
import { ReactNode } from "react";

export interface Series { label: string; color: string; values: number[] }

const W = 560;
const H = 150;
const PAD = { l: 34, r: 6, t: 8, b: 20 };
const GRID_LINES = 3;

const compact = (n: number): string => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${(n / 1e3).toFixed(1)}k` : n % 1 ? n.toFixed(n < 1 ? 3 : 2) : String(n));

/** A top of the axis that makes the three gridlines land on round numbers (1, 2, 5 times a power of ten). */
export function niceMax(max: number, floor = GRID_LINES): number {
  const raw = Math.max(max, floor) / GRID_LINES;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].find((m) => m * mag >= raw - 1e-12) ?? 10;
  return step * mag * GRID_LINES;
}
const shortDay = (iso: string): string => new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });

function Frame({ days, max, label, children }: { days: string[]; max: number; label: string; children: ReactNode }) {
  const ticks = Array.from({ length: GRID_LINES + 1 }, (_, i) => (max * i) / GRID_LINES);
  const y = (v: number) => PAD.t + (H - PAD.t - PAD.b) * (1 - v / max);
  const xs = [0, Math.floor((days.length - 1) / 2), days.length - 1];
  const step = (W - PAD.l - PAD.r) / days.length;
  return (<svg className="adm-chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} preserveAspectRatio="none">
    {ticks.map((t) => <g key={t}><line x1={PAD.l} x2={W - PAD.r} y1={y(t)} y2={y(t)} className="adm-grid" />
      <text x={PAD.l - 5} y={y(t) + 3} textAnchor="end" className="adm-tick">{compact(t)}</text></g>)}
    {children}
    {xs.map((i) => <text key={i} x={PAD.l + step * (i + 0.5)} y={H - 5} textAnchor="middle" className="adm-tick">{shortDay(days[i])}</text>)}
  </svg>);
}

/** Stacked bars per day. */
export function BarChart({ days, series, label, unit = "" }: { days: string[]; series: Series[]; label: string; unit?: string }) {
  const totals = days.map((_, i) => series.reduce((s, x) => s + (x.values[i] || 0), 0));
  const max = niceMax(Math.max(0, ...totals));
  const step = (W - PAD.l - PAD.r) / days.length;
  const bw = Math.max(2, step * 0.66);
  const h = (v: number) => ((H - PAD.t - PAD.b) * v) / max;
  return (<Frame days={days} max={max} label={label}>{days.map((d, i) => {
    let base = H - PAD.b;
    return (<g key={d}><title>{`${shortDay(d)}: ${series.map((s) => `${compact(s.values[i] || 0)}${unit} ${s.label}`).join(", ")}`}</title>
      {series.map((s) => { const v = s.values[i] || 0; base -= h(v);
        return v ? <rect key={s.label} x={PAD.l + step * i + (step - bw) / 2} y={base} width={bw} height={h(v)} rx={1.5} fill={s.color} /> : null; })}</g>);
  })}</Frame>);
}

/** One line with a soft area under it. */
export function LineChart({ days, values, color, label, unit = "", floor = GRID_LINES }: { days: string[]; values: number[]; color: string; label: string; unit?: string; floor?: number }) {
  const max = niceMax(Math.max(0, ...values), floor);
  const step = (W - PAD.l - PAD.r) / days.length;
  const pts = values.map((v, i): [number, number] => [PAD.l + step * (i + 0.5), PAD.t + (H - PAD.t - PAD.b) * (1 - v / max)]);
  const line = pts.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  const area = `${line} L${pts[pts.length - 1][0].toFixed(1)},${H - PAD.b} L${pts[0][0].toFixed(1)},${H - PAD.b} Z`;
  return (<Frame days={days} max={max} label={label}><path d={area} fill={color} opacity={0.14} /><path d={line} fill="none" stroke={color} strokeWidth={2} strokeLinejoin="round" />
    {pts.map(([x, y], i) => <circle key={days[i]} cx={x} cy={y} r={2.6} fill={color}><title>{`${shortDay(days[i])}: ${compact(values[i])}${unit}`}</title></circle>)}</Frame>);
}

export function Legend({ items }: { items: { label: string; color: string }[] }) {
  return <div className="adm-legend">{items.map((i) => <span key={i.label}><i style={{ background: i.color }} />{i.label}</span>)}</div>;
}

/** Horizontal share bars: one row per part, with the count and its share of the total. */
export function ShareBars({ parts, empty }: { parts: { label: string; value: number; color: string; hint?: string }[]; empty: string }) {
  const total = parts.reduce((s, p) => s + p.value, 0);
  if (!total) return <p className="muted small">{empty}</p>;
  return (<div className="adm-share">{parts.map((p) => (
    <div key={p.label} className="adm-share-row" title={p.hint}><span>{p.label}</span>
      <span className="adm-share-track"><span style={{ width: `${(100 * p.value) / total}%`, background: p.color }} /></span>
      <b>{p.value}</b><span className="muted small">{Math.round((100 * p.value) / total)}%</span></div>))}</div>);
}

/** A bar for a value against a cap; turns amber near the cap and red at it. */
export function Meter({ value, cap }: { value: number; cap: number }) {
  const pct = cap > 0 ? Math.min(100, (100 * value) / cap) : 0;
  const tone = pct >= 100 ? "var(--bad)" : pct >= 80 ? "var(--c-amber)" : "var(--c-sky)";
  return <div className="adm-meter" role="img" aria-label={cap ? `${Math.round(pct)} percent of the budget used` : "No budget set"}><span style={{ width: `${pct}%`, background: tone }} /></div>;
}

/** A tiny trend line for a table cell or tile. */
export function Spark({ values, color }: { values: number[]; color: string }) {
  const max = Math.max(1e-9, ...values);
  const n = Math.max(1, values.length - 1);
  const d = values.map((v, i) => `${i ? "L" : "M"}${((100 * i) / n).toFixed(1)},${(22 - (20 * v) / max).toFixed(1)}`).join(" ");
  return <svg className="adm-spark" viewBox="0 0 100 24" preserveAspectRatio="none" aria-hidden="true"><path d={d} fill="none" stroke={color} strokeWidth={1.8} vectorEffect="non-scaling-stroke" /></svg>;
}
