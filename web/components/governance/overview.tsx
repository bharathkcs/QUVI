"use client";
/** Governance overview, in plain words: which AI is connected, four figures for the last 7 days (results, finished on
 *  their own, waiting for a person, blocked or flagged), one small chart of the week explained in a sentence, background
 *  jobs that need a retry, and (for people without the Controls tab) the controls in place, folded away. */
import { ReactNode } from "react";
import { api, errorText } from "@/lib/api";
import { useApp } from "@/lib/app";
import { humanize, niceDate } from "@/lib/humanize";
import type { RunsPage } from "@/lib/models";
import { Icon, IconName } from "../icons";
import { Badge, KpiStrip, Section } from "../x";
import { DayCount, GovData, hiddenTextCount, lastWeek, pct, TabKey } from "./data";

interface Guard { title: string; what: string; evidence: ReactNode }

export function useGuards(d: GovData, go: (k: TabKey) => void): Guard[] {
  const { t } = useApp();
  const runs = d.runs.items || [];
  const ai = d.ai || {};
  return [
    { title: "A person approves every award", what: "The app only recommends a supplier. An award happens only when someone confirms it, and their name and reason are recorded.",
      evidence: <button className="link" onClick={() => go("decisions")}>{d.dec.length} {t(d.dec.length === 1 ? "decision waiting for a person" : "decisions waiting for a person")}</button> },
    { title: "Every fact links to its source", what: "Comparisons and answers cite the exact document, page and line. Quotes are checked word for word against the document.",
      evidence: <>{t("Applied to every answer and comparison")}</> },
    { title: "Says “not found” instead of guessing", what: "If a fact cannot be checked against the documents, it is removed. If nothing can be checked, the assistant says so.",
      evidence: <>{t("Covered by the safety tests")}</> },
    { title: "Hidden instructions in documents are ignored", what: "Supplier files are scanned for text aimed at the AI. It is flagged, shown to you and ignored.",
      evidence: <>{hiddenTextCount(d.docs)} {t("piece(s) of hidden text caught in this project")}</> },
    { title: "The assistant is read-only", what: "Chat cannot award, change or delete anything. Requests to do so are declined and pointed to the right screen.",
      evidence: <>{t("Enforced on the server, not just in the screen")}</> },
    { title: "Unknown names are refused", what: "Questions about companies, people or facts that are not in this project are declined rather than answered from general knowledge.",
      evidence: <>{t("Checked before any search runs")}</> },
    { title: "Monthly AI spending cap", what: "AI spend is capped each month. At the cap, the app switches to checked rules only, so nothing stops working.",
      evidence: <>USD {Number(ai.spent_usd_month || 0).toFixed(2)} {t("spent")} · {ai.budget_usd ? `${t("cap")} USD ${ai.budget_usd}` : t("no cap needed while no AI provider is connected")}</> },
    { title: "Complete audit trail", what: "Every AI result is stored with its inputs, sources, confidence, model and cost.",
      evidence: <button className="link" onClick={() => go("activity")}>{runs.length}{runs.length >= 200 ? "+" : ""} {t("records")}</button> },
  ];
}

/** "AI provider: not connected — every result produced by checked rules" or which kind of model is connected. */
export function useProviderText(d: GovData): { title: string; body: string; icon: IconName } {
  const ai = d.ai || {};
  if (!ai.llm_configured) return { icon: "lock", title: "AI provider: not connected", body: "Every result is produced by checked rules and trained prediction models running inside this system. No text leaves it." };
  const kind = ai.mode === "local" ? "a local AI model (on your own servers)" : ai.mode === "hybrid" ? "local and cloud AI models" : "a cloud AI model";
  return { icon: "globe", title: "AI provider: connected", body: `Uses ${kind} for wording and reading documents. Every answer is still checked against its sources before you see it.` };
}

/** The controls in place as a table: what each does and the evidence for it in this project. */
export function ControlsTable({ guards }: { guards: Guard[] }) {
  const { t } = useApp();
  return (
    <div className="tablewrap" tabIndex={0}>
      <table className="x-table">
        <thead><tr><th>{t("Control")}</th><th>{t("Status")}</th><th>{t("What it does")}</th><th>{t("In this project")}</th></tr></thead>
        <tbody>{guards.map((g) => <tr key={g.title}>
          <td className="strong">{t(g.title)}</td><td><Badge tone="ok">{t("On")}</Badge></td>
          <td className="small">{t(g.what)}</td><td className="small">{g.evidence}</td></tr>)}</tbody>
      </table>
    </div>);
}

function DeadLetters({ dl, onRetry }: { dl: NonNullable<RunsPage["dead_letter"]>; onRetry: () => void }) {
  const { t, toast } = useApp();
  const retry = async (id: string) => { try { await api(`/runs/dead-letter/${id}/retry`, { method: "POST" }); toast(t("Retry queued."), "ok"); onRetry(); } catch (e) { toast(errorText(e), "bad"); } };
  return (
    <Section title={t("Background jobs that need a retry")} total={dl.length}>
      <table className="x-table"><thead><tr><th>{t("Job")}</th><th>{t("What went wrong")}</th><th className="num">{t("Attempts")}</th><th /></tr></thead>
        <tbody>{dl.map((x) => <tr key={x.id}><td>{humanize(x.event)}</td><td className="small mono">{x.error}</td><td className="num">{x.attempts ?? 1}</td>
          <td className="num"><button className="ghost sm" data-retry={x.id} onClick={() => retry(x.id)}><Icon name="refresh" size={13} />{t("Retry")}</button></td></tr>)}</tbody></table>
    </Section>);
}

const PARTS: [keyof Omit<DayCount, "day" | "total">, string][] = [["ok", "Finished on its own"], ["human", "Handed to a person"], ["missing", "Needed more data"], ["failed", "Failed"]];

/** Seven stacked day bars with a plain-words reading above them. */
function WeekChart({ days, words }: { days: DayCount[]; words: string }) {
  const { t, locale } = useApp();
  const max = Math.max(1, ...days.map((d) => d.total));
  const dayName = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString(locale, { weekday: "short" });
  return (
    <figure className="gv-week">
      <figcaption>{words}</figcaption>
      <div className="gv-days" role="img" aria-label={words}>
        {days.map((d) => (
          <div key={d.day} className="gv-day" title={`${dayName(d.day)}: ${d.total}`}>
            <span className="gv-n">{d.total || ""}</span>
            <span className="gv-col" style={{ height: `${Math.round((d.total / max) * 100)}%` }}>
              {PARTS.map(([k]) => d[k] > 0 && <i key={k} className={k} style={{ flexGrow: d[k] }} />)}</span>
            <span className="gv-dl">{dayName(d.day)}</span>
          </div>))}
      </div>
      <ul className="gv-legend">{PARTS.map(([k, l]) => <li key={k}><i className={k} />{t(l)}</li>)}</ul>
    </figure>);
}

export function Overview({ d, go, onRetry, showControls }: { d: GovData; go: (k: TabKey) => void; onRetry: () => void; showControls: boolean }) {
  const { t, locale } = useApp();
  const guards = useGuards(d, go);
  const wk = lastWeek(d.runs.items || []);
  const n = (s: string[]) => wk.runs.filter((r) => s.includes(r.status)).length;
  const total = wk.runs.length, ok = n(["ok"]), human = n(["needs_human"]), missing = n(["insufficient_data"]), failed = n(["failed", "error"]);
  const flagged = hiddenTextCount(d.docs);
  const busiest = wk.days.reduce((b, x) => (x.total > b.total ? x : b), wk.days[0]);
  const period = wk.current ? t("In the last 7 days") : `${t("In the 7 days up to")} ${niceDate(wk.end, locale)}`;
  const words = total
    ? `${period} ${t("the AI produced")} ${total} ${t(total === 1 ? "result" : "results")}: ${ok} ${t("finished on their own")} (${pct(ok, total)}%), ${human} ${t("handed to a person")}, ${missing} ${t("needed more data")}${failed ? `, ${failed} ${t("failed")}` : ""}. ${t("Busiest day")}: ${new Date(`${busiest.day}T00:00:00`).toLocaleDateString(locale, { weekday: "long" })} (${busiest.total}).`
    : t("The AI has not produced any results in this project yet.");
  const p = useProviderText(d);
  const dl = d.runs.dead_letter || [];
  return (
    <div className="x-stack">
      <div className="x-note"><Icon name={p.icon} size={16} /><span><b>{t(p.title)}</b> · {t(p.body)}</span></div>
      <KpiStrip label={t("AI this week")} items={[
        { label: t("AI results"), value: total, hint: wk.current ? t("last 7 days") : t("latest 7 days of activity"), href: "/governance/?tab=activity" },
        { label: t("Finished on their own"), value: ok, hint: `${pct(ok, total)}% · ${t("checked against sources")}` },
        { label: t("Waiting for a person"), value: d.dec.length, hint: t("decisions to approve"), href: "/governance/?tab=decisions", strong: d.dec.length > 0 },
        { label: t("Blocked or flagged"), value: flagged + failed, hint: `${flagged} ${t("hidden text")} · ${failed} ${t("failed")}`, strong: flagged + failed > 0 },
      ]} />
      {dl.length > 0 && <DeadLetters dl={dl} onRetry={onRetry} />}
      <Section title={t("What the AI did this week")}><WeekChart days={wk.days} words={words} /></Section>
      {!showControls && <details className="x-card gv-fold">
        <summary><Icon name="shield" size={15} /><b>{t("Controls in place")}</b><Badge tone="ok">{guards.length} {t("of")} {guards.length} {t("on")}</Badge>
          <Icon name="chevronDown" size={15} className="gv-chev" /></summary>
        <ControlsTable guards={guards} />
      </details>}
    </div>);
}
