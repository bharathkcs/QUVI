"use client";
/** Replies of the project assistant, laid out like a modern chat: while the answer is prepared a short list of steps ticks
 *  through; then the answer is plain flowing text (headings, lists and tables from the answer itself) revealed block by
 *  block, followed by a collapsible sources row, an icon row for copy and feedback, and follow-up questions. */
import { useCallback, useState } from "react";
import { useApp } from "@/lib/app";
import { assistantName, docName } from "@/lib/humanize";
import type { AskAnswer, AskSource } from "@/lib/models";
import type { Faq, PageGuide } from "./assistant-guides";
import { STEPS, Turn } from "./assistant-rules";
import { AnswerFoot, CiteProps, FollowUps, followupsOf, plainText, splitSections, useReveal } from "./assistant/answer-view";
import { rate, settle } from "./assistant-engine";
import { Icon } from "./icons";
import { Markdown, parseBlocks } from "./markdown";

/** While an answer is being prepared: the steps, a tick on the finished ones and a spinner on the current one. */
export function Progress({ step, docs }: { step: number; docs: number | null }) {
  const { t } = useApp();
  const now = Math.min(step, STEPS.length - 1);
  return (
    <div className="as-think" role="status" aria-label={`${t(STEPS[now])}…`}>
      <ol className="as-steps">{STEPS.map((s, i) => {
        const st = i < now ? "done" : i === now ? "now" : "todo";
        return (
          <li key={s} className={`as-st ${st}`}>
            <span className="as-st-i" aria-hidden="true">{st === "done" ? <Icon name="check" size={11} strokeWidth={3} /> : st === "now" ? <span className="as-spin" /> : null}</span>
            <span>{t(s)}{i === 0 && docs ? <span className="as-st-n"> · {docs} {t(docs === 1 ? "document" : "documents")}</span> : null}</span>
          </li>);
      })}</ol>
    </div>
  );
}

type OnSource = (s: AskSource, n: number) => void;
type OnAsk = (q: string) => void;
interface BodyProps { tn: Turn; a: AskAnswer; num: Record<string, number>; onSource: OnSource; onAsk: OnAsk }

function useCite(a: AskAnswer, num: Record<string, number>, onSource: OnSource): CiteProps {
  const byId = Object.fromEntries((a.sources || []).map((s) => [s.id, s]));
  const labels = Object.fromEntries((a.citations ?? []).filter((c) => c.label).map((c) => [c.label as string, c.id]));
  return { labels, onCite: (id) => byId[id] && onSource(byId[id], num[id]), citeNumber: (id) => num[id] ?? null };
}

/** The answer text as one markdown document, without the "Sources" and "You could also ask" sections the service appends
 *  (sources sit in the sources row; follow-ups are buttons). */
function bodyOf(md: string): string {
  const { lead, sections } = splitSections(md);
  const parts = sections.map((s) => `### ${s.title}\n${s.body.trim()}`);
  return [lead, ...parts].filter(Boolean).join("\n\n");
}

/** A compact, collapsible row naming what the answer was built from. */
function SourcesRow({ sources, onSource }: { sources: AskSource[]; onSource: OnSource }) {
  const { t } = useApp();
  const [open, setOpen] = useState(false);
  if (!sources.length) return null;
  return (
    <div className="as-srcrow">
      <button type="button" className="as-srcbtn" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name="file" size={13} />{t("Sources")}<span className="as-srcn">{sources.length}</span>
        <Icon name={open ? "chevronUp" : "chevronDown"} size={13} /></button>
      {open && <SourceList sources={sources} onSource={onSource} />}
    </div>);
}

interface AfterProps { tn: Turn; a: AskAnswer; copyText: string; onSource: OnSource; onAsk: OnAsk }

/** Everything under the answer text: sources, the action row and follow-up questions. */
function AfterAnswer({ tn, a, copyText, onSource, onAsk }: AfterProps) {
  return (
    <div className="as-after">
      <SourcesRow sources={a.sources || []} onSource={onSource} />
      <AnswerFoot copyText={copyText} feedback={tn.feedback} onRate={(v) => rate(tn.n, v)} />
      <FollowUps qs={followupsOf(a)} onAsk={onAsk} />
    </div>);
}

function Refused({ a }: { a: AskAnswer }) {
  const { t } = useApp();
  return (
    <div className="ans-card flat"><p className="answer">{a.answer}</p>
      <p className="as-note">{t("I can't make changes from chat. Awards, approvals and emails stay with a person.")}</p></div>
  );
}

/** The answer's markdown, revealed block by block when it has just arrived; the rest appears once it is all shown. */
function Revealed({ tn, a, text, cite, copyText, onSource, onAsk, lede, note }: AfterProps & { text: string; cite: CiteProps; lede?: string; note?: string }) {
  const { t } = useApp();
  const n = tn.n;
  const done = useCallback(() => settle(n), [n]);
  const { shown, revealing } = useReveal(parseBlocks(text).length, !!tn.fresh, done);
  return (
    <div className={`ans-card flat ${revealing ? "revealing" : ""}`}>
      {a.ai_notice && <p className="as-notice" role="note"><Icon name="info" size={13} />{t(a.ai_notice)}</p>}
      {lede && <p className="as-lede">{lede}</p>}
      <div className="md-flow"><Markdown text={text} limit={shown} {...cite} /></div>
      {!revealing && <>
        {note && <p className="as-note">{note}</p>}
        <AfterAnswer tn={tn} a={a} copyText={copyText} onSource={onSource} onAsk={onAsk} />
      </>}
    </div>
  );
}

function Abstained({ tn, a, num, onSource, onAsk }: BodyProps) {
  const { t } = useApp();
  const cite = useCite(a, num, onSource);
  const { sections } = splitSections(a.answer_markdown || "");
  const rest = sections.filter((s) => !/couldn't find/i.test(s.title));
  const headline = sections.find((s) => /couldn't find/i.test(s.title))?.body.trim()
    || String(a.abstain_reason && !["unknown_entity", "verification_failed"].includes(a.abstain_reason) ? a.abstain_reason : a.answer).replace(/\s*\[S\d+\]/g, "");
  const text = [headline, ...rest.map((s) => `### ${s.title}\n${s.body.trim()}`)].join("\n\n");
  return <Revealed tn={tn} a={a} text={text} cite={cite} copyText={plainText(text)} onSource={onSource} onAsk={onAsk}
    lede={t("I couldn't find this in your project documents.")} />;
}

function Verified({ tn, a, num, onSource, onAsk }: BodyProps) {
  const { t } = useApp();
  const cite = useCite(a, num, onSource);
  const md = a.answer_markdown || a.answer;
  const text = bodyOf(md) || a.answer;
  const note = a.status === "partially_verified" ? t("Some details could not be checked against the documents.") : undefined;
  return <Revealed tn={tn} a={a} text={text} cite={cite} copyText={plainText(text)} onSource={onSource} onAsk={onAsk} note={note} />;
}

/** The newer `citations` list (one entry per quoted line) replaces the older, shorter `sources` list when the answer has it. */
export function withCitations(a: AskAnswer): AskAnswer {
  if (!a.citations?.length) return a;
  const sources: AskSource[] = a.citations.map((c) => ({ id: c.id, type: c.type === "document" ? "document" : "record", filename: c.document ?? undefined,
    page: c.page ?? undefined, line: c.line_start ?? null, bbox: c.bbox ?? null, quote: c.quote ?? null, agent: c.agent ?? undefined, verified: c.verified }));
  return { ...a, sources };
}

interface AnswerProps { tn: Turn; onSource: OnSource; onAsk: OnAsk }

export function AnswerCard({ tn, onSource, onAsk }: AnswerProps) {
  if (!tn.a) return null;
  const a = withCitations(tn.a);
  const num: Record<string, number> = Object.fromEntries((a.sources || []).map((s, i) => [s.id, i + 1]));
  const props = { tn, a, num, onSource, onAsk };
  if (a.status === "refused" || a.refused_action) return <Refused a={a} />;
  return a.abstain ? <Abstained {...props} /> : <Verified {...props} />;
}

/** Compact list of what an answer was built from. One line per source; click to read the exact line. */
export function SourceList({ sources, onSource }: { sources: AskSource[]; onSource: OnSource }) {
  return (
    <div className="srcs">{sources.map((s, i) => <SourceRow key={s.id} s={s} n={i + 1} onSource={onSource} />)}</div>);
}

export function SourceRow({ s, n, onSource }: { s: AskSource; n: number; onSource: OnSource }) {
  const { t } = useApp();
  return (
    <button type="button" className="srcc" onClick={() => onSource(s, n)}>
      <span className="num">{n}</span>
      <span className="grow u-min0">
        <span className="st">
          {s.type === "document" ? docName(s.filename) : `${t("Saved result")}: ${assistantName(s.agent)}`}
          {s.type === "document" && <span className="muted"> · {t("page")} {s.page}</span>}</span>
        {s.quote && <span className="sq">“{s.quote}”</span>}
      </span>
      <Icon name="chevronRight" size={14} />
    </button>);
}

export function GuideAnswer({ guide, faq }: { guide: PageGuide; faq: Faq | null }) {
  const { t } = useApp();
  return (
    <div className="ans-card flat">
      {faq ? <ul className="claims">{faq.a.map((x) => <li key={x}>{t(x)}</li>)}</ul>
        : <><p className="answer">{t(guide.about)}</p><ul className="claims">{guide.faq[0].a.map((x) => <li key={x}>{t(x)}</li>)}</ul></>}
    </div>);
}

export function BlockedAnswer() {
  const { t } = useApp();
  return (
    <div className="ans-card flat">
      <p className="answer">{t("I only answer questions about this project's documents, bids, items and decisions, and I always follow the project's rules. Please ask about the project.")}</p>
    </div>);
}
