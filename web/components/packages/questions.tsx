"use client";
/** The Questions tab: everything asked and answered about one package's bids, in one place.
 *  How it works, a count of what needs you, the questions QUVI drafted from gaps in the bids, the threads (filterable),
 *  and a form to record a supplier's question or post a notice to every supplier. */
import { useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp } from "@/lib/app";
import type { Clarification } from "@/lib/models";
import { Icon, IconName } from "../icons";
import { Chip, Empty, Panel, useFmtDate } from "../ui";
import { LineTabs } from "../x";
import { ClarificationDrafts } from "../views/leveling";

type Call = (fn: () => Promise<unknown>, msg: string) => Promise<void>;
type Filter = "all" | "open" | "done";

export interface QuestionsProps {
  pkgId: string; clar: Clarification[]; invited: string[]; onChange: () => void;
  drafts?: string[]; emails?: Record<string, string>; subject?: string; reference?: string;
}

const HOW: [IconName, string, string][] = [
  ["sparkles", "QUVI finds the gaps", "After bids are compared, QUVI drafts a question for every missing or unclear item."],
  ["mail", "You ask the supplier", "Send a drafted question by email, or the supplier asks you through their bid link."],
  ["ask", "Record and answer", "Every question and reply is kept here, with the date, so nothing is lost."],
  ["users", "Tell everyone if needed", "If an answer changes the scope, share it with all suppliers so the bids stay fair."],
];

function initials(name: string): string {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w.charAt(0).toUpperCase()).join("") || "?";
}

function HowItWorks() {
  const { t } = useApp();
  return (
    <ol className="qx-how" aria-label={t("How questions work")}>
      {HOW.map(([icon, title, text], i) => (
        <li key={title}><span className="qx-how-ic" aria-hidden="true"><Icon name={icon} size={16} /></span>
          <div><b><span className="qx-how-n">{i + 1}.</span> {t(title)}</b><p className="small muted">{t(text)}</p></div></li>))}
    </ol>);
}

function Stats({ clar, drafts }: { clar: Clarification[]; drafts: number }) {
  const { t } = useApp();
  const open = clar.filter((c) => !c.answer).length;
  const items: [string, number, string][] = [
    [t("Suggested by QUVI"), drafts, "iris"], [t("Waiting for your answer"), open, open ? "amber" : "grey"],
    [t("Answered"), clar.length - open, "green"], [t("Shared with all suppliers"), clar.filter((c) => c.shared_with_all).length, "sky"]];
  return <div className="qx-stats">{items.map(([l, n, hue]) => <div key={l} className={`qx-stat hue-${hue}`}><b>{n}</b><span>{l}</span></div>)}</div>;
}

function AnswerForm({ c, call }: { c: Clarification; call: Call }) {
  const { t } = useApp();
  return (
    <form className="qa-form"
      onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget);
        call(() => api(`/clarifications/${c.id}`, { method: "PATCH", body: { answer: f.get("answer"), shared_with_all: !!f.get("all") } }), "Answer saved."); }}>
      <textarea name="answer" rows={2} required aria-label={t("Your answer")} placeholder={t("Type your answer…")} />
      <div className="row space"><label className="check"><input type="checkbox" name="all" />{t("Share with all suppliers")}</label>
        <button className="sm"><Icon name="send" size={13} />{t("Save answer")}</button></div></form>);
}

function Thread({ c, call }: { c: Clarification; call: Call }) {
  const { t } = useApp();
  const fmt = useFmtDate();
  const who = c.vendor || t("Your note");
  return (
    <li className={`qx-thread ${c.answer ? "answered" : "open"}`}>
      <div className="qx-q"><span className={`pk-av ${c.vendor ? "hue-sky" : "hue-violet"}`} aria-hidden="true">{initials(who)}</span>
        <div className="grow u-min0"><div className="qx-meta"><b>{who}</b><span className="small muted">{fmt(c.created_at)}</span>
          <Chip label={t(c.answer ? "Answered" : "Waiting for your answer")} cls={c.answer ? "ok" : "warn"} /></div>
          <p>{c.question}</p></div></div>
      {c.answer ? <div className="qx-a"><span className="pk-av hue-green" aria-hidden="true"><Icon name="check" size={14} /></span>
        <div className="grow"><div className="qx-meta"><b>{t("Answer")}</b>{c.shared_with_all && <Chip label={t("Shared with all suppliers")} cls="info" />}</div>
          <p>{c.answer}</p></div></div> : <AnswerForm c={c} call={call} />}
    </li>);
}

function Threads({ clar, call }: { clar: Clarification[]; call: Call }) {
  const { t } = useApp();
  const [f, setF] = useState<Filter>("all");
  const open = clar.filter((c) => !c.answer);
  const shown = f === "open" ? open : f === "done" ? clar.filter((c) => c.answer) : clar;
  return (
    <Panel icon="ask" tone="info" title={t("Questions and answers")} sub={t("Newest first. Answer anything waiting so every bid can be compared fairly.")}>
      {clar.length ? <>
        <LineTabs label={t("Show questions")} idPrefix="qx" panels={false} cur={f} onPick={(k) => setF(k as Filter)} tabs={[
          { key: "all", label: t("All"), count: clar.length }, { key: "open", label: t("Waiting"), count: open.length, alert: open.length > 0 },
          { key: "done", label: t("Answered"), count: clar.length - open.length }]} />
        {shown.length ? <ul className="qx-threads">{shown.map((c) => <Thread key={c.id} c={c} call={call} />)}</ul>
          : <p className="x-none"><Icon name="check" size={14} />{t(f === "open" ? "Nothing is waiting for an answer." : "No answered questions yet.")}</p>}
      </> : <Empty icon="ask" tone="grey" title={t("No questions recorded yet.")}
        hint={t("Questions a supplier sends through their bid link appear here. You can also record one below.")} />}
    </Panel>);
}

function AddQuestion({ pkgId, invited, call }: { pkgId: string; invited: string[]; call: Call }) {
  const { t } = useApp();
  return (
    <Panel icon="plus" tone="info" title={t("Record a question or post a notice")} sub={t("Use this for a question a supplier asked by phone or email, or a scope change every supplier should know about.")}>
      <form id="addq" className="qx-add" onSubmit={(e) => { e.preventDefault(); const f = e.currentTarget, d = new FormData(f);
        call(async () => { await api(`/packages/${pkgId}/clarifications`, { method: "POST", body: { question: d.get("question"),
          answer: d.get("answer") || null, vendor: d.get("vendor") || null, shared_with_all: !!d.get("all") } }); f.reset(); }, "Saved."); }}>
        <label>{t("Who is it from?")}<select name="vendor"><option value="">{t("Me (a notice or note)")}</option>{invited.map((v) => <option key={v}>{v}</option>)}</select></label>
        <label className="qx-wide">{t("Question or notice")}<textarea name="question" rows={2} required minLength={3} placeholder={t("For example: Is the 3-year warranty included in your price?")} /></label>
        <label className="qx-wide">{t("Answer (optional, you can add it later)")}<textarea name="answer" rows={2} /></label>
        <div className="qx-add-foot qx-wide"><label className="check"><input type="checkbox" name="all" />{t("Share with all suppliers")}</label>
          <button><Icon name="check" size={15} />{t("Save")}</button></div>
      </form>
    </Panel>);
}

export function QuestionsTab({ pkgId, clar, invited, onChange, drafts = [], emails, subject, reference }: QuestionsProps) {
  const { t, toast } = useApp();
  const call: Call = async (fn, msg) => { try { await fn(); toast(t(msg), "ok"); onChange(); } catch (e) { toast(errorText(e), "bad"); } };
  return (
    <div className="x-stack">
      <section className="x-card qx-intro" aria-label={t("How questions work")}>
        <Stats clar={clar} drafts={drafts.length} />
        <HowItWorks />
      </section>
      <ClarificationDrafts drafts={drafts} emails={emails} subject={subject} reference={reference} />
      <Threads clar={clar} call={call} />
      <AddQuestion pkgId={pkgId} invited={invited} call={call} />
    </div>);
}
