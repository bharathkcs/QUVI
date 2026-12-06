"use client";
/** The item's journey, like a parcel tracker: the stages from order to site with dates, and a route map where the
 *  vehicle sits at its most likely position today. "Play journey" animates the whole trip once (skipped under
 *  reduced motion). Alerts on the route show as pulsing markers on the stop they name. */
import Link from "next/link";
import { useCallback, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useApp } from "@/lib/app";
import { niceDate } from "@/lib/humanize";
import { Icon } from "../icons";
import { currentStage, legMode, Mode, MODE_ICON, MODE_LABEL, routeProgress, Stage, Stop } from "./model";

const W = 820, H = 230, PAD = 70, MID = 118, AMP = 34;
const PLAY_MS = 6500;

const fmt = (d: Date | null, locale: string) => (d ? niceDate(d.toISOString(), locale) : null);
const reducedMotion = () => typeof window !== "undefined" &&
  (matchMedia("(prefers-reduced-motion: reduce)").matches || document.documentElement.dataset.motion === "reduced");

/** Stop positions along a gentle wave, and a smooth path through them. */
function layout(n: number): { pts: [number, number][]; d: string } {
  const pts = Array.from({ length: n }, (_, i): [number, number] =>
    [n === 1 ? W / 2 : PAD + (i * (W - 2 * PAD)) / (n - 1), MID + (i === 0 || i === n - 1 ? 0 : (i % 2 ? -AMP : AMP))]);
  const d = pts.map(([x, y], i) => {
    if (!i) return `M${x} ${y}`;
    const [px, py] = pts[i - 1], cx = (px + x) / 2;
    return `C${cx} ${py} ${cx} ${y} ${x} ${y}`;
  }).join(" ");
  return { pts, d };
}

export function StageStepper({ stages, cur }: { stages: Stage[]; cur: number }) {
  const { t, locale } = useApp();
  return (
    <ol className="jr-steps" aria-label={t("Delivery stages")}>
      {stages.map((s, i) => {
        const state = i < cur ? "done" : i === cur ? "now" : "next";
        return (
          <li key={s.key} className={`jr-step ${state}`} aria-current={state === "now" ? "step" : undefined}>
            <span className="jr-dot"><Icon name={state === "done" ? "check" : s.icon} size={state === "now" ? 17 : 15} /></span>
            <span className="jr-lbl"><b>{t(s.label)}</b>
              <span className="small">{fmt(s.date, locale) ?? t("Date not known yet")}</span>
              {state === "now" && <span className="jr-now">{t("Most likely here today")}</span>}</span>
          </li>);
      })}
    </ol>);
}

interface MapProps { stops: Stop[]; mode: Mode; progress: number; playing: boolean; onDone: () => void }

/** Moves the vehicle along the path: to `progress`, or through the whole trip while playing. */
function useVehicle(path: React.RefObject<SVGPathElement | null>, progress: number, playing: boolean, onDone: () => void) {
  const [pos, setPos] = useState<[number, number]>([PAD, MID]);
  const [k, setK] = useState(progress);
  useLayoutEffect(() => {
    const el = path.current; if (!el) return;
    const at = (f: number) => { const p = el.getPointAtLength(el.getTotalLength() * f); setPos([p.x, p.y]); setK(f); };
    if (!playing) { at(progress); return; }
    const start = performance.now(); let raf = 0;
    const step = (now: number) => {
      const f = Math.min(1, (now - start) / PLAY_MS), e = f < .5 ? 2 * f * f : 1 - Math.pow(-2 * f + 2, 2) / 2;
      at(e); if (f < 1) raf = requestAnimationFrame(step); else onDone();
    };
    raf = requestAnimationFrame(step);
    return () => cancelAnimationFrame(raf);
  }, [path, progress, playing, onDone]);
  return { pos, k };
}

function StopPin({ s, x, y, i }: { s: Stop; x: number; y: number; i: number }) {
  const icon = s.kind === "origin" ? "factory" : s.kind === "site" ? "building" : s.kind === "port" ? "ship" : "pin";
  const below = i % 2 === 0;
  return (
    <g className={`jr-pin ${s.kind} ${s.alert ? (s.alert.severity >= 8 ? "alert bad" : "alert warn") : ""}`}>
      {s.alert && <circle className="jr-pulse" cx={x} cy={y} r={16} />}
      <circle className="jr-pin-bg" cx={x} cy={y} r={14} />
      <Icon name={s.alert ? "alert" : icon} size={15} x={x - 7.5} y={y - 7.5} />
      <text className="jr-name" x={x} y={below ? y + 34 : y - 24} textAnchor="middle">{s.name.length > 22 ? `${s.name.slice(0, 21)}…` : s.name}</text>
      {s.alert && <text className="jr-sev" x={x} y={below ? y + 49 : y - 39} textAnchor="middle">{`Alert · severity ${s.alert.severity}`}</text>}
      <title>{s.alert ? `${s.name}: ${s.alert.message}` : s.name}</title>
    </g>);
}

export function RouteMap({ stops, mode, progress, playing, onDone }: MapProps) {
  const { t } = useApp();
  const { pts, d } = useMemo(() => layout(stops.length), [stops.length]);
  const path = useRef<SVGPathElement>(null);
  const { pos, k } = useVehicle(path, progress, playing, onDone);
  const label = `${t("Route")}: ${stops.map((s) => s.name).join(" → ")}. ${MODE_LABEL[mode]}.`;
  return (
    <svg className={`jr-map mode-${mode}`} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label}>
      <defs>
        <linearGradient id="jr-grad" x1="0" x2="1"><stop offset="0" stopColor="var(--c-iris)" /><stop offset="1" stopColor="var(--c-teal)" /></linearGradient>
        <pattern id="jr-dots" width="18" height="18" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1.1" className="jr-dot-grid" /></pattern>
      </defs>
      <rect width={W} height={H} rx="14" fill="url(#jr-dots)" />
      {mode === "ship" && <path className="jr-waves" d={`M0 ${H - 26} q 20 -8 40 0 t 40 0 t 40 0 t 40 0 t 40 0 t 40 0 t 40 0 t 40 0 t 40 0 t 40 0 t 40 0 t 40 0 t 40 0 t 40 0 t 40 0 t 40 0 t 40 0 t 40 0 t 40 0 t 40 0 t 40 0`} />}
      <path ref={path} className="jr-road" d={d} pathLength={1000} />
      <path className="jr-ahead" d={d} pathLength={1000} strokeDasharray="6 8" />
      <path className="jr-done" d={d} pathLength={1000} strokeDasharray={`${k * 1000} 1000`} />
      {pts.slice(1).map(([x, y], i) => {
        const [px, py] = pts[i], m = legMode(stops[i], stops[i + 1], mode);
        return m !== mode ? <g key={`leg-${i}`} className="jr-leg"><circle cx={(px + x) / 2} cy={(py + y) / 2} r={11} />
          <Icon name={MODE_ICON[m]} size={13} x={(px + x) / 2 - 6.5} y={(py + y) / 2 - 6.5} /></g> : null;
      })}
      {stops.map((s, i) => <StopPin key={`${s.name}-${i}`} s={s} x={pts[i][0]} y={pts[i][1]} i={i} />)}
      <g className={`jr-vehicle ${playing ? "moving" : ""}`} transform={`translate(${pos[0]} ${pos[1]})`}>
        <circle className="jr-halo" r={22} /><circle className="jr-body" r={17} />
        <Icon name={MODE_ICON[mode]} size={19} x={-9.5} y={-9.5} />
      </g>
    </svg>);
}

interface JourneyProps { stops: Stop[]; stages: Stage[]; mode: Mode }

export function Journey({ stops, stages, mode }: JourneyProps) {
  const { t, locale } = useApp();
  const [playing, setPlaying] = useState(false);
  const cur = currentStage(stages);
  const prog = routeProgress(stages);
  const next = stages[cur + 1];
  const stop = useCallback(() => setPlaying(false), []);
  const where = cur < 0 ? t("Not ordered yet") : t(stages[cur].label);
  return (
    <div className="jr" id="journey">
      <div className="jr-head">
        <span className={`jr-mode mode-${mode}`}><Icon name={MODE_ICON[mode]} size={22} /></span>
        <div className="grow u-min0"><div className="jr-kicker">{t(MODE_LABEL[mode])} · {stops.length ? `${stops[0].name} → ${stops[stops.length - 1].name}` : t("Route not known yet")}</div>
          <h3 className="jr-title">{where}</h3>
          {next && <p className="small muted u-m0">{t("Next")}: <b>{t(next.label)}</b>{next.date ? ` · ${fmt(next.date, locale)}` : ""}</p>}</div>
        {stops.length > 1 && <button type="button" className="ghost sm" id="jr-play" disabled={playing || reducedMotion()} onClick={() => setPlaying(true)}>
          <Icon name="play" size={13} />{t(playing ? "Playing…" : "Play journey")}</button>}
      </div>
      <StageStepper stages={stages} cur={cur} />
      {stops.length > 1 ? <div className="jr-mapwrap"><RouteMap stops={stops} mode={mode} progress={prog} playing={playing} onDone={stop} /></div>
        : <p className="jr-empty small muted"><Icon name="pin" size={14} /> {t("The delivery route appears here once the supplier's origin is known.")}</p>}
      {stops.some((s) => s.alert) && <p className="small jr-alertnote"><Icon name="alert" size={14} /> {t("A disruption is reported on this route.")} <Link href="/alerts/">{t("See alerts")}</Link></p>}
    </div>);
}

/** A compact progress track for lists: the mode icon at the item's position from order to site. */
export function MiniTrack({ progress, mode, tone, label }: { progress: number | null; mode: Mode; tone: string; label: string }) {
  const p = progress ?? 0;
  return (
    <span className={`mt ${tone} ${progress == null ? "unknown" : ""}`} role="img" aria-label={label}>
      <span className="mt-track"><span className="mt-fill" style={{ width: `${Math.max(3, p * 100)}%` }} /></span>
      <span className="mt-veh" style={{ left: `${p * 100}%` }}><Icon name={MODE_ICON[mode]} size={13} /></span>
      <span className="mt-end"><Icon name="pin" size={11} /></span>
    </span>);
}
