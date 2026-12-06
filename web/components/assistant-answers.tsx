"use client";
/** Answer cards of the project assistant: progress, verified/partial/abstained/refused answers, sources, guide and blocked replies. */
import { useCallback, useState } from "react";
import { useApp } from "@/lib/app";
import { assistantName, docName } from "@/lib/humanize";
import type { AskAnswer, AskSource } from "@/lib/models";
import type { Faq, PageGuide } from "./assistant-guides";
import { STEPS, Turn } from "./assistant-rules";
import { AnswerFoot, CiteProps, ConfidenceMeter, plainText, SectionBlock, splitSections, useTypewriter } from "./assistant/answer-view";
import { rate, settle } from "./assistant-engine";
import { Icon } from "./icons";
import { Markdown } from "./markdown";

export function Progress({ step, docs }: { step: number; docs: number | null }) {
  const { t } = useApp();
  return (
    <div className="as-progress" role="status">
      <div className="as-thinking" aria-hidden="true"><span /><span /><span /></div>
      {STEPS.map((s, i) => (
        <div key={s} className={`ps ${i < step ? "done" : i === step ? "now" : ""}`}>
          <span className="pi">{i < step ? <Icon name="check" size={11} /> : i === step ? <span className="spin" /> : null}</span>
          {i === 1 && docs ? `${t("Searching")} ${docs} ${t("project documents and saved decisions")}` : t(s)}
        </div>))}
    </div>
  );
}

type OnSource = (s: AskSource, n: number) => void;
interface CardProps { tn: Turn; a: AskAnswer; num: Record<string, number>; suggestions: string[]; onAsk: (q: string) => void; onSource: OnSource; showSources: boolean }

function Refused({ a }: { a: AskAnswer }) {
  const { t } = useApp();
  return (
    <div className="ans-card info"><div className="ans-head"><Icon name="lock" size={16} />{t("I can't make changes from chat")}</div>
      <p className="answer">{a.answer}</p>
      <p className="small muted">{t("This keeps every decision with a person and on the record.")}</p></div>
  );
}

function FollowUps({ items, onAsk, label }: { items: string[]; onAsk: (q: string) => void; label: string }) {
  const { t } = useApp();
  if (!items.length) return null;
  return (
    <div className="as-follow"><div className="as-label">{t(label)}</div>
      <div className="as-chips row-wrap">{items.slice(0, 4).map((s) => <button key={s} type="button" className="as-chip" onClick={() => onAsk(s)}>
        <Icon name="sparkles" size={13} />{t(s)}</button>)}</div></div>);
}

function useCite(a: AskAnswer, num: Record<string, number>, onSource: OnSource): CiteProps {
  const byId = Object.fromEntries((a.sources || []).map((s) => [s.id, s]));
  const labels = Object.fromEntries((a.citations ?? []).filter((c) => c.label).map((c) => [c.label as string, c.id]));
  return { labels, onCite: (id) => byId[id] && onSource(byId[id], num[id]), citeNumber: (id) => num[id] ?? null };
}

function Abstained({ a, num, suggestions, onAsk, onSource, showSources }: CardProps) {
  const { t } = useApp();
  const cite = useCite(a, num, onSource);
  const { sections } = splitSections(a.answer_markdown || "");
  const body = sections.filter((s) => !/couldn't find/i.test(s.title));
  const headline = sections.find((s) => /couldn't find/i.test(s.title))?.body.trim()
    || String(a.abstain_reason && !["unknown_entity", "verification_failed"].includes(a.abstain_reason) ? a.abstain_reason : a.answer).replace(/\s*\[S\d+\]/g, "");
  const followups = a.followups?.length ? a.followups : suggestions;
  return (
    <div className="ans-card abst">
      <div className="ans-lead warn"><span className="lead-i"><Icon name="search" size={16} /></span>
        <div><b>{t("I couldn't find this in your project")}</b><p>{headline}</p></div></div>
      <p className="small muted">{t("Rather than guess, the assistant only answers from this project's documents and saved results.")}</p>
      {body.map((s, i) => <SectionBlock key={s.title} s={s} i={i} cite={cite} />)}
      {showSources && (a.sources || []).length > 0 && <SourceList sources={a.sources || []} onSource={onSource} />}
      <FollowUps items={followups} onAsk={onAsk} label="Try asking" />
    </div>
  );
}

function Lead({ text, fresh, done, cite }: { text: string; fresh: boolean; done: () => void; cite: CiteProps }) {
  const typed = useTypewriter(text, fresh, done);
  return <div className="lead-text"><Markdown text={typed || " "} {...cite} /></div>;
}

function Verified({ tn, a, num, suggestions, onAsk, onSource, showSources }: CardProps) {
  const { t } = useApp();
  const cite = useCite(a, num, onSource);
  const md = a.answer_markdown || a.answer;
  const { lead, sections } = splitSections(md);
  const [revealed, setRevealed] = useState(!tn.fresh);
  const done = useCallback(() => { setRevealed(true); settle(tn.n); }, [tn.n]);
  const partial = a.status === "partially_verified";
  const followups = a.followups?.length ? a.followups : a.follow_ups?.length ? a.follow_ups : suggestions;
  const nSrc = (a.sources || []).length;
  return (
    <div className={`ans-card rich ${tn.fresh ? "fresh" : ""}`}>
      <div className={`ans-lead ${partial ? "warn" : "ok"}`}>
        <span className="lead-i"><Icon name={partial ? "alert" : "sparkles"} size={16} /></span>
        <div className="grow u-min0">
          <div className="lead-top"><b>{t(partial ? "Partly verified answer" : "Answer")}</b><span className="grow" /><ConfidenceMeter value={a.confidence} /></div>
          <Lead text={lead || a.answer} fresh={!!tn.fresh} done={done} cite={cite} />
        </div></div>
      {revealed && sections.map((s, i) => <SectionBlock key={`${s.title}-${i}`} s={s} i={i} cite={cite} />)}
      {revealed && showSources && nSrc > 0 && <SourceList sources={a.sources || []} onSource={onSource} />}
      {revealed && <FollowUps items={followups} onAsk={onAsk} label="Ask a follow-up" />}
      <AnswerFoot sources={nSrc} ms={tn.ms} copyText={plainText(md)} feedback={tn.feedback} onRate={(v) => rate(tn.n, v)} />
    </div>
  );
}

/** The newer `citations` list (one entry per quoted line) replaces the older, shorter `sources` list when the answer has it. */
export function withCitations(a: AskAnswer): AskAnswer {
  if (!a.citations?.length) return a;
  const sources: AskSource[] = a.citations.map((c) => ({ id: c.id, type: c.type === "document" ? "document" : "record", filename: c.document ?? undefined,
    page: c.page ?? undefined, line: c.line_start ?? null, bbox: c.bbox ?? null, quote: c.quote ?? null, agent: c.agent ?? undefined, verified: c.verified }));
  return { ...a, sources };
}

interface AnswerProps { tn: Turn; suggestions: string[]; onAsk: (q: string) => void; onSource: OnSource; showSources?: boolean }

export function AnswerCard({ tn, suggestions, onAsk, onSource, showSources = true }: AnswerProps) {
  if (!tn.a) return null;
  const a = withCitations(tn.a);
  const num: Record<string, number> = Object.fromEntries((a.sources || []).map((s, i) => [s.id, i + 1]));
  const props = { tn, a, num, suggestions, onAsk, onSource, showSources };
  if (a.status === "refused" || a.refused_action) return <Refused a={a} />;
  return a.abstain ? <Abstained {...props} /> : <Verified {...props} />;
}

const SOURCES_SHOWN = 3;
export function SourceList({ sources, onSource, open: startOpen = false }: { sources: AskSource[]; onSource: OnSource; open?: boolean }) {
  const { t } = useApp();
  const [all, setAll] = useState(startOpen);
  const shown = all ? sources : sources.slice(0, SOURCES_SHOWN);
  return (
    <div className="srcs"><div className="as-label">{t("Sources")} <span className="n">{sources.length}</span></div>
      {shown.map((s, i) => <SourceRow key={s.id} s={s} n={i + 1} onSource={onSource} />)}
      {sources.length > SOURCES_SHOWN && <button type="button" className="link small" aria-expanded={all} onClick={() => setAll(!all)}>
        {all ? t("Show fewer") : `${t("Show all")} (${sources.length})`}</button>}
    </div>);
}

export function SourceRow({ s, n, onSource }: { s: AskSource; n: number; onSource: OnSource }) {
  const { t } = useApp();
  return (
    <button type="button" className="srcc" onClick={() => onSource(s, n)}>
      <span className="num">{n}</span>
      <span className="grow u-min0">
        <span className="st"><Icon name={s.type === "document" ? "file" : "database"} size={13} />
          {s.type === "document" ? docName(s.filename) : `${t("Saved result")}: ${assistantName(s.agent)}`}
          {s.type === "document" && <span className="muted"> · {t("page")} {s.page}</span>}</span>
        {s.quote && <span className="sq">“{s.quote}”</span>}
      </span>
      <Icon name="chevronRight" size={14} />
    </button>);
}

export function GuideAnswer({ guide, faq, onAsk }: { guide: PageGuide; faq: Faq | null; onAsk: (q: string) => void }) {
  const { t } = useApp();
  return (
    <div className="ans-card guide"><div className="ans-head"><Icon name="book" size={16} />{t("Guide")}: {t(guide.title)}</div>
      {faq ? <ul className="claims">{faq.a.map((x) => <li key={x}>{t(x)}</li>)}</ul>
        : <><p className="answer">{t(guide.about)}</p><ul className="claims">{guide.faq[0].a.map((x) => <li key={x}>{t(x)}</li>)}</ul></>}
      <div className="as-chips row-wrap">{guide.faq.filter((f) => f !== faq).slice(0, 2).map((f) => <button key={f.q}
        type="button" className="as-chip guide" onClick={() => onAsk(f.q)}><Icon name="book" size={13} />{t(f.q)}</button>)}</div>
    </div>);
}

export function BlockedAnswer() {
  const { t } = useApp();
  return (
    <div className="ans-card info"><div className="ans-head"><Icon name="shield" size={16} />{t("I can't help with that")}</div>
      <p className="answer">{t("I only answer questions about this project's documents, bids, items and decisions, and I always follow the project's rules. Please ask about the project.")}</p>
      <p className="small muted">{t("This request was not sent anywhere.")}</p></div>);
}
