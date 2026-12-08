/** Console visuals beyond the day charts: the funnel, ranked "top" lists, a donut, and the live status pill.
 *  Dependency-free SVG/CSS; colours from the --c-* tokens; text stays black. */
import { ReactNode } from "react";

export const HUES = ["var(--c-iris)", "var(--c-teal)", "var(--c-violet)", "var(--c-amber)", "var(--c-sky)", "var(--c-pink)", "var(--c-rose)"];

export interface Named { name: string; n: number }

/** Steps that narrow: each bar is its share of the first step, with the drop from the step before. */
export function Funnel({ steps }: { steps: { step: string; n: number }[] }) {
  const top = Math.max(1, ...steps.map((s) => s.n));
  return (<ol className="adm-funnel">{steps.map((s, i) => {
    const prev = i ? steps[i - 1].n : s.n;
    const conv = prev ? Math.round((100 * s.n) / prev) : 0;
    return (<li key={s.step} style={{ ["--w" as string]: `${Math.max(4, (100 * s.n) / top)}%`, ["--h" as string]: HUES[i % HUES.length] }}>
      <span className="adm-funnel-l"><b>{s.step}</b>{i > 0 && <span className="small muted">{prev ? `${conv}% of the step before` : "—"}</span>}</span>
      <span className="adm-funnel-bar"><span /></span><b className="adm-funnel-n">{s.n.toLocaleString()}</b></li>);
  })}</ol>);
}

/** A ranked list with a bar per row (top cities, countries, browsers ...). */
export function RankBars({ rows, color, empty = "No data yet." }: { rows: Named[]; color: string; empty?: string }) {
  const max = Math.max(1, ...rows.map((r) => r.n));
  const total = rows.reduce((s, r) => s + r.n, 0);
  if (!rows.length) return <p className="adm-empty">{empty}</p>;
  return (<ol className="adm-rank">{rows.map((r, i) => (
    <li key={r.name}><span className="adm-rank-i">{i + 1}</span><span className="adm-rank-name" title={r.name}>{r.name}</span>
      <span className="adm-rank-track"><span style={{ width: `${(100 * r.n) / max}%`, background: color }} /></span>
      <b>{r.n}</b><span className="small muted">{Math.round((100 * r.n) / total)}%</span></li>))}</ol>);
}

const R = 34;
const CIRC = 2 * Math.PI * R;

/** A donut with its legend; the middle shows the total. */
export function Donut({ rows, label }: { rows: Named[]; label: string }) {
  const total = rows.reduce((s, r) => s + r.n, 0);
  if (!total) return <p className="adm-empty">No data yet.</p>;
  const lens = rows.map((r) => (CIRC * r.n) / total);
  const starts = lens.map((_, i) => lens.slice(0, i).reduce((a, b) => a + b, 0));
  return (<div className="adm-donut"><svg viewBox="0 0 90 90" role="img" aria-label={`${label}: ${rows.map((r) => `${r.name} ${r.n}`).join(", ")}`}>
    <circle cx="45" cy="45" r={R} className="adm-donut-bg" />
    {rows.map((r, i) => (
      <circle key={r.name} cx="45" cy="45" r={R} fill="none" stroke={HUES[i % HUES.length]} strokeWidth="12" strokeDasharray={`${lens[i]} ${CIRC - lens[i]}`}
        strokeDashoffset={-starts[i]} transform="rotate(-90 45 45)"><title>{`${r.name}: ${r.n}`}</title></circle>))}
    <text x="45" y="43" textAnchor="middle" className="adm-donut-v">{total.toLocaleString()}</text><text x="45" y="56" textAnchor="middle" className="adm-donut-l">total</text></svg>
    <ul className="adm-donut-key">{rows.map((r, i) => <li key={r.name}><i style={{ background: HUES[i % HUES.length] }} />{r.name}<b>{Math.round((100 * r.n) / total)}%</b></li>)}</ul></div>);
}

export type LiveState = "up" | "slow" | "warn" | "down" | "idle";
const STATE_WORD: Record<LiveState, string> = { up: "Alive", slow: "Slow", warn: "Attention", down: "Down", idle: "Not in use" };

/** A soft pill with a pulsing dot: green alive, amber slow/attention, red down, grey not used. */
export function LivePill({ state, children }: { state: LiveState; children?: ReactNode }) {
  return <span className={`adm-live ${state}`}><i aria-hidden="true" />{children ?? STATE_WORD[state]}</span>;
}

/** 12 small bars, one per five minutes over the last hour. */
export function MiniBars({ values, color, label }: { values: number[]; color: string; label: string }) {
  const max = Math.max(1, ...values);
  return (<div className="adm-minibars" role="img" aria-label={`${label}: ${values.join(", ")}`}>{values.map((v, i) => (
    <span key={i} title={`${60 - i * 5} to ${55 - i * 5} min ago: ${v}`} style={{ height: `${Math.max(4, (100 * v) / max)}%`, background: color }} />))}</div>);
}

export const duration = (s: number): string => (s >= 86400 ? `${Math.floor(s / 86400)} d ${Math.floor((s % 86400) / 3600)} h`
  : s >= 3600 ? `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min` : s >= 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s} s`);
