"use client";
/** Pieces of an assistant reply: splitting the answer's markdown, the block-by-block reveal of a fresh answer, the action
 *  row (copy, helpful, not helpful) and the follow-up questions under it. */
import { useEffect, useState } from "react";
import { useApp } from "@/lib/app";
import type { AskAnswer } from "@/lib/models";
import { Icon } from "../icons";
import { reducedMotion } from "./motion";

export interface Section { title: string; body: string }

/** Sections the reply shows elsewhere (the sources row, the follow-up buttons). */
const HIDDEN = /^(sources|you could also ask)$/i;
const FOLLOW_HEADING = /^#{1,4}\s+you could also ask\b/i;
const MAX_FOLLOWUPS = 3;
/** The whole reveal stays under ~1.5 s however long the answer is; short answers still reveal at a readable pace. */
const REVEAL_TOTAL_MS = 1200;
const REVEAL_MIN_STEP_MS = 45;
const REVEAL_MAX_STEP_MS = 180;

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

/** The bullet points of a "You could also ask" section, for answers that carry follow-ups only in their text. */
function followupsInText(md: string | undefined): string[] {
  const lines = (md || "").replace(/\r\n?/g, "\n").split("\n");
  const at = lines.findIndex((l) => FOLLOW_HEADING.test(l));
  if (at < 0) return [];
  const out: string[] = [];
  for (const l of lines.slice(at + 1)) {
    if (/^#{1,4}\s/.test(l)) break;
    const m = /^\s*(?:[-*•]|\d+[.)])\s+(.*)$/.exec(l);
    if (m) out.push(m[1].replace(/\*\*/g, "").trim());
  }
  return out;
}

/** Up to three follow-up questions: the answer's `followups` (or older `follow_ups`), else the ones in its text. */
export function followupsOf(a: AskAnswer): string[] {
  const list = a.followups?.length ? a.followups : a.follow_ups?.length ? a.follow_ups : followupsInText(a.answer_markdown);
  return [...new Set(list.map((q) => q.trim()).filter(Boolean))].slice(0, MAX_FOLLOWUPS);
}

/** Reveals `total` blocks one after another when `on` (an answer that just arrived), then calls `done` once. With less
 *  motion asked for, or for an answer read before, everything shows at once. */
export function useReveal(total: number, on: boolean, done: () => void): { shown: number; revealing: boolean } {
  const [animate] = useState(() => on && !reducedMotion());
  const [shown, setShown] = useState(() => (animate ? 1 : total));
  const finished = shown >= total;
  useEffect(() => {
    if (finished) { done(); return; }
    const gap = Math.min(REVEAL_MAX_STEP_MS, Math.max(REVEAL_MIN_STEP_MS, REVEAL_TOTAL_MS / total));
    const id = setTimeout(() => setShown((n) => n + 1), gap);
    return () => clearTimeout(id);
  }, [finished, shown, total, done]);
  return { shown: Math.min(shown, total), revealing: animate && !finished };
}

export interface CiteProps { labels: Record<string, string>; onCite: (id: string) => void; citeNumber: (id: string) => number | null }

const THUMB = "M7 10v12M15 5.9 14 10h5.8a2 2 0 0 1 1.9 2.6l-2.3 8a2 2 0 0 1-1.9 1.4H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.8a2 2 0 0 0 1.8-1.1L12 2a3.1 3.1 0 0 1 3 3.9Z";
function Thumb({ down }: { down?: boolean }) {
  return (
    <svg width={15} height={15} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round" strokeLinejoin="round"
      aria-hidden="true" focusable="false" className={down ? "flip" : undefined}><path d={THUMB} /></svg>);
}

interface FootProps { copyText: string; feedback?: "up" | "down"; onRate: (v: "up" | "down") => void }

/** Quiet icon row under an answer: copy, helpful, not helpful. */
export function AnswerFoot({ copyText, feedback, onRate }: FootProps) {
  const { t, toast } = useApp();
  const copy = async () => {
    try { await navigator.clipboard.writeText(copyText); toast(t("Answer copied")); } catch { toast(t("Copy is not available in this browser"), "bad"); }
  };
  return (
    <div className="ans-foot2">
      <button type="button" className="icon af-b" onClick={copy} aria-label={t("Copy answer")} title={t("Copy answer")}><Icon name="copy" size={15} /></button>
      <button type="button" className={`icon af-b ${feedback === "up" ? "on" : ""}`} aria-pressed={feedback === "up"} onClick={() => onRate("up")}
        aria-label={t("Helpful")} title={t("Helpful")}><Thumb /></button>
      <button type="button" className={`icon af-b ${feedback === "down" ? "on bad" : ""}`} aria-pressed={feedback === "down"} onClick={() => onRate("down")}
        aria-label={t("Not helpful")} title={t("Not helpful")}><Thumb down /></button>
    </div>);
}

/** Follow-up questions as chips; selecting one asks it. */
export function FollowUps({ qs, onAsk }: { qs: string[]; onAsk: (q: string) => void }) {
  const { t } = useApp();
  if (!qs.length) return null;
  return (
    <div className="as-fups" role="group" aria-label={t("Follow-up questions")}>
      {qs.map((q) => <button key={q} type="button" className="as-fu" onClick={() => onAsk(q)}>
        <Icon name="arrowRight" size={12} /><span>{q}</span></button>)}
    </div>);
}
