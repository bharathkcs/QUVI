"use client";
/** Governance overview: the posture at a glance (safeguards on, how the AI is set up), headline figures in plain words,
 *  how every saved result ended, the safeguards with live evidence, and background jobs that need a retry. */
import { ReactNode } from "react";
import { api, errorText } from "@/lib/api";
import { useApp } from "@/lib/app";
import { assistantName, humanize, plain, subjectLabel } from "@/lib/humanize";
import type { RunsPage } from "@/lib/models";
import { Icon, IconName } from "../icons";
import { Badge, KpiStrip, NoneRow, Section } from "../x";
import { GovData, hiddenTextCount, Outcomes, outcomes, pct, TabKey } from "./data";

interface Guard { icon: IconName; title: string; what: string; evidence: ReactNode; hue: string }

function useGuards(d: GovData, go: (k: TabKey) => void): Guard[] {
  const { t } = useApp();
  const runs = d.runs.items || [];
  const ai = d.ai || {};
  return [
    { icon: "users", hue: "iris", title: "A person approves every award", what: "The app only recommends a supplier. An award happens only when someone confirms it, and their name and reason are recorded.",
      evidence: <>{d.dec.length} {t(d.dec.length === 1 ? "decision is waiting for a person right now" : "decisions are waiting for a person right now")}</> },
    { icon: "link", hue: "teal", title: "Every fact links to its source", what: "Comparisons and answers cite the exact document, page and line. Quotes are checked word for word against the document.",
      evidence: <>{t("Applied to every answer and comparison")}</> },
    { icon: "help", hue: "sky", title: "Says “not found” instead of guessing", what: "If a fact cannot be checked against the documents, it is removed. If nothing can be checked, the assistant says so.",
      evidence: <button className="link" onClick={() => go("safety")}>{t("Try it under Safety tests")}</button> },
    { icon: "scan", hue: "violet", title: "Hidden instructions in documents are ignored",
      what: "Supplier files are scanned for text aimed at the AI (for example “ignore previous instructions”). It is flagged, shown to you and ignored.",
      evidence: <>{hiddenTextCount(d.docs)} {t("piece(s) of hidden text caught in this project")}</> },
    { icon: "lock", hue: "amber", title: "The assistant is read-only", what: "Chat cannot award, change or delete anything. Requests to do so are declined and pointed to the right screen.",
      evidence: <>{t("Enforced on the server, not just in the screen")}</> },
    { icon: "xCircle", hue: "rose", title: "Unknown names are refused", what: "Questions about companies, people or facts that are not in this project are declined rather than answered from general knowledge.",
      evidence: <>{t("Checked before any search runs")}</> },
    { icon: "wallet", hue: "green", title: "Monthly AI spending cap", what: "AI spend is capped each month. At the cap, the app switches to checked rules only, so nothing stops working.",
      evidence: <>USD {Number(ai.spent_usd_month || 0).toFixed(2)} {t("spent")} · {ai.budget_usd ? `${t("cap")} USD ${ai.budget_usd}` : t("no cap needed while no AI provider is connected")}</> },
    { icon: "history", hue: "sky", title: "Complete audit trail", what: "Every AI result is stored with its inputs, sources, confidence, model and cost, and can be reviewed at any time.",
      evidence: <><button className="link" onClick={() => go("audit")}>{runs.length}{runs.length >= 200 ? "+" : ""} {t("records")}</button> {t("in this project")}</> },
  ];
}

/** "AI provider: not connected — every result produced by checked rules" or which kind of model is connected. */
export function useProviderText(d: GovData): { title: string; body: string; icon: IconName } {
  const ai = d.ai || {};
  if (!ai.llm_configured) return { icon: "lock", title: "AI provider: not connected", body: "Every result is produced by checked rules and trained prediction models running inside this system. No text leaves it." };
  const kind = ai.mode === "local" ? "a local AI model (on your own servers)" : ai.mode === "hybrid" ? "local and cloud AI models" : "a cloud AI model";
  return { icon: "globe", title: "AI provider: connected", body: `Uses ${kind} for wording and reading documents. Every answer is still checked against its sources before you see it.` };
}

const LOG_ROWS = 12;
const RUN_WORD: Record<string, string> = { ok: "FINISHED", needs_human: "TO_PERSON", insufficient_data: "NEEDS_DATA", failed: "FAILED", error: "FAILED" };

/** One line per AI result, newest first, like a system log. The full, searchable log is the Audit log tab. */
function ActivityLog({ d, go }: { d: GovData; go: (k: TabKey) => void }) {
  const { t } = useApp();
  const runs = [...(d.runs.items || [])].sort((a, b) => b.started_at.localeCompare(a.started_at)).slice(0, LOG_ROWS);
  const stamp = (iso: string) => iso.replace("T", " ").slice(0, 19);
  return (
    <Section title={t("Recent AI activity")} total={(d.runs.items || []).length}
      extra={<button type="button" className="ghost sm" onClick={() => go("audit")}>{t("Open the full audit log")}<Icon name="arrowRight" size={13} /></button>}>
      {runs.length ? <div className="gv-log" role="log" aria-label={t("Recent AI activity")}>
        {runs.map((r) => <div key={r.id} className={`gv-line s-${r.status}`}>
          <span className="ts">{stamp(r.started_at)}</span><span className="ag">{assistantName(r.agent)}</span>
          <span className="st">{RUN_WORD[r.status] || String(r.status).toUpperCase()}</span>
          <span className="sj">{subjectLabel(r.subject)}</span><span className="msg">{plain(r.summary)}</span></div>)}
      </div> : <NoneRow text={t("No AI activity recorded yet.")} />}
    </Section>);
}

function Controls({ guards }: { guards: Guard[] }) {
  const { t } = useApp();
  return (
    <Section title={t("Controls")} total={guards.length} extra={<Badge tone="ok">{guards.length} {t("of")} {guards.length} {t("on")}</Badge>}>
      <table className="x-table">
        <thead><tr><th>{t("Control")}</th><th>{t("Status")}</th><th>{t("What it does")}</th><th>{t("Evidence in this project")}</th></tr></thead>
        <tbody>{guards.map((g) => <tr key={g.title}>
          <td className="strong">{t(g.title)}</td><td><Badge tone="ok">{t("On")}</Badge></td>
          <td className="small">{t(g.what)}</td><td className="small">{g.evidence}</td></tr>)}</tbody>
      </table>
    </Section>);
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

function OverviewStats({ d, o }: { d: GovData; o: Outcomes }) {
  const { t } = useApp();
  const flagged = hiddenTextCount(d.docs);
  return <KpiStrip label={t("AI activity at a glance")} items={[
    { label: t("Results logged"), value: o.total, hint: t("every AI result") },
    { label: t("Finished alone"), value: o.ok, hint: `${pct(o.ok, o.total)}%` },
    { label: t("Left to a person"), value: o.human, hint: `${pct(o.human, o.total)}%` },
    { label: t("Needed more data"), value: o.missing, hint: `${pct(o.missing, o.total)}%` },
    ...(o.failed ? [{ label: t("Failed"), value: o.failed, hint: t("retried automatically"), strong: true }] : []),
    { label: t("Hidden text blocked"), value: flagged, hint: t("in supplier documents"), strong: flagged > 0 },
  ]} />;
}

export function Overview({ d, go, onRetry }: { d: GovData; go: (k: TabKey) => void; onRetry: () => void }) {
  const { t } = useApp();
  const guards = useGuards(d, go);
  const o = outcomes(d.runs.items || []);
  const dl = d.runs.dead_letter || [];
  const p = useProviderText(d);
  return (
    <div className="x-stack">
      <div className="x-note"><Icon name={p.icon} size={16} /><span><b>{t(p.title)}</b> · {t(p.body)}</span></div>
      <OverviewStats d={d} o={o} />
      {dl.length > 0 && <DeadLetters dl={dl} onRetry={onRetry} />}
      <ActivityLog d={d} go={go} />
      <Controls guards={guards} />
    </div>);
}
