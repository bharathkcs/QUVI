"use client";
/** A verified answer, laid out for reading: the direct answer first in a callout (typed in once when it arrives), then
 *  each section in its own tinted block (why, comparison table, key figures as tiles, risks, next step, what the
 *  documents say), then follow-up questions and a footer with sources, timing, copy and feedback. */
import { ReactNode, useEffect, useState } from "react";
import { useApp } from "@/lib/app";
import { confidenceWord } from "@/lib/humanize";
import { Icon, IconName } from "../icons";
import { Markdown } from "../markdown";

export interface Section { title: string; body: string }
type Kind = "why" | "table" | "figures" | "risk" | "next" | "docs" | "info";
interface Look { kind: Kind; icon: IconName; tone: string }

/** Sections the answer card shows elsewhere (sources list, follow-up chips). */
const HIDDEN = /^(sources|you could also ask)$/i;
const RULES: [RegExp, Look][] = [
  [/key (numbers|figures)|in numbers/i, { kind: "figures", icon: "gauge", tone: "iris" }],
  [/risk|watch[- ]outs?|caution|concern/i, { kind: "risk", icon: "alert", tone: "amber" }],
  [/next step|what to do|recommend/i, { kind: "next", icon: "arrowRight", tone: "green" }],
  [/documents say|evidence|quote/i, { kind: "docs", icon: "file", tone: "grey" }],
  [/^why|reason|because/i, { kind: "why", icon: "help", tone: "sky" }],
  [/comparison|against|estimate|table|side by side|breakdown/i, { kind: "table", icon: "grid", tone: "violet" }],
];

export function lookOf(s: Section): Look {
  const hit = RULES.find(([re]) => re.test(s.title));
  if (hit) return hit[1];
  return s.body.includes("|") ? { kind: "table", icon: "grid", tone: "violet" } : { kind: "info", icon: "layers", tone: "teal" };
}

/** Text before the first heading (the direct answer) and the headed sections after it. */
export function splitSections(md: string): { lead: string; sections: Section[] } {
  const lead: string[] = [];
  const sections: Section[] = [];
  for (const line of md.replace(/\r\n?/g, "\n").split("\n")) {
    const h = /^#{1,4}\s+(.*)$/.exec(line);
    if (h) sections.push({ title: h[1].trim(), body: "" });
    else if (sections.length) sections[sections.length - 1].body += `${line}\n`;
    else lead.push(line);
  }
  return { lead: lead.join("\n").trim(), sections: sections.filter((s) => s.body.trim() && !HIDDEN.test(s.title)) };
}

/** Plain text for the clipboard: no citation markers, no markdown table rules. */
export function plainText(md: string): string {
  return md.replace(/\s*\[[^\]\n]{1,80}\]/g, "").replace(/^\|?\s*:?-{2,}.*$/gm, "").replace(/\*\*/g, "").replace(/\n{3,}/g, "\n\n").trim();
}

const reducedMotion = (): boolean => typeof window !== "undefined" &&
  (document.documentElement.dataset.motion === "reduced" || window.matchMedia("(prefers-reduced-motion: reduce)").matches);

/** Reveals `text` a few characters at a time when `on` (an answer that just arrived), then calls `done`. */
export function useTypewriter(text: string, on: boolean, done: () => void): string {
  const [shown, setShown] = useState(on && !reducedMotion() ? 0 : text.length);
  useEffect(() => {
    if (shown >= text.length) { if (on) done(); return; }
    const step = Math.max(3, Math.ceil(text.length / 45));
    const id = setTimeout(() => setShown((n) => Math.min(text.length, n + step)), 16);
    return () => clearTimeout(id);
  }, [shown, text, on, done]);
  return text.slice(0, shown);
}

export interface CiteProps { labels: Record<string, string>; onCite: (id: string) => void; citeNumber: (id: string) => number | null }

function Figures({ body, cite }: { body: string; cite: CiteProps }) {
  const items = body.split("\n").map((l) => /^\s*[-*•]\s+(.*)$/.exec(l)?.[1]).filter((x): x is string => !!x);
  if (!items.length) return <Markdown text={body} {...cite} />;
  return (
    <div className="fig-grid">{items.map((it, i) => {
      const at = it.indexOf(":");
      const label = at > 0 && at < 48 ? it.slice(0, at) : "";
      const value = label ? it.slice(at + 1).trim() : it;
      return <div className="fig" key={i}>{label && <span className="fig-l">{label}</span>}<Markdown text={value} {...cite} /></div>;
    })}</div>);
}

export function SectionBlock({ s, i, cite }: { s: Section; i: number; cite: CiteProps }) {
  const { t } = useApp();
  const look = lookOf(s);
  return (
    <section className={`ans-sec k-${look.kind} t-${look.tone}`} style={{ ["--i" as string]: i }}>
      <h4 className="ans-sec-h"><span className="ans-sec-i"><Icon name={look.icon} size={13} /></span>{t(s.title)}</h4>
      {look.kind === "figures" ? <Figures body={s.body} cite={cite} /> : <Markdown text={s.body} {...cite} />}
    </section>);
}

export function ConfidenceMeter({ value }: { value: number | null | undefined }) {
  const { t } = useApp();
  const c = confidenceWord(value);
  const pct = value == null ? 0 : Math.round(value * 100);
  return (
    <span className={`conf-m ${c.tone}`} title={t("How sure the assistant is, based on how well the sources match")}>
      <span className="conf-bar" aria-hidden="true"><span style={{ width: `${pct}%` }} /></span>{t("Confidence")}: {t(c.label)}</span>);
}

const THUMB = "M7 10v12M15 5.9 14 10h5.8a2 2 0 0 1 1.9 2.6l-2.3 8a2 2 0 0 1-1.9 1.4H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.8a2 2 0 0 0 1.8-1.1L12 2a3.1 3.1 0 0 1 3 3.9Z";
function Thumb({ down }: { down?: boolean }) {
  return (
    <svg width={15} height={15} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round"
      aria-hidden="true" focusable="false" style={down ? { transform: "rotate(180deg)" } : undefined}><path d={THUMB} /></svg>);
}

interface FootProps { sources: number; ms?: number; copyText: string; feedback?: "up" | "down"; onRate: (v: "up" | "down") => void; extra?: ReactNode }

export function AnswerFoot({ sources, ms, copyText, feedback, onRate, extra }: FootProps) {
  const { t, toast } = useApp();
  const copy = async () => {
    try { await navigator.clipboard.writeText(copyText); toast(t("Answer copied")); } catch { toast(t("Copy is not available in this browser"), "bad"); }
  };
  return (
    <div className="ans-foot2">
      <span className="af-meta"><Icon name="checkCircle" size={13} />{sources} {t(sources === 1 ? "source checked" : "sources checked")}
        {ms != null && <> · {(ms / 1000).toFixed(1)} s</>}</span>
      {extra}
      <span className="grow" />
      <button type="button" className="icon af-b" onClick={copy} aria-label={t("Copy answer")} title={t("Copy answer")}><Icon name="copy" size={15} /></button>
      <button type="button" className={`icon af-b ${feedback === "up" ? "on" : ""}`} aria-pressed={feedback === "up"} onClick={() => onRate("up")}
        aria-label={t("Helpful")} title={t("Helpful")}><Thumb /></button>
      <button type="button" className={`icon af-b ${feedback === "down" ? "on bad" : ""}`} aria-pressed={feedback === "down"} onClick={() => onRate("down")}
        aria-label={t("Not helpful")} title={t("Not helpful")}><Thumb down /></button>
    </div>);
}
