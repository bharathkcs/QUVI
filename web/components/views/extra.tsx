"use client";
/** Shared pieces used by several pages: route strip, spec-vs-submittal split view, simple tabs, the package
 *  Questions and Documents tabs, the AI budget banner, the mobile bottom bar and the alert preferences form. */
import { ReactNode, useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import { useHash } from "@/lib/hooks";
import { docName, humanize, verdict } from "@/lib/humanize";
import { Icon, IconName } from "../icons";
import { Chip, Empty, Panel, PdfHighlight, Tip, useFmtDate } from "../ui";
import { DetailScope, LineTabs } from "../x";
import type { SettingsResponse, AlertRow, Clarification, Evidence, DocRow, SubmittalEnvelope } from "@/lib/models";

// ------------------------------------------------------------------ route strip (origin → ports → site, alert markers)
export function RouteStrip({ route, origin, alerts }: { route: string[]; origin?: string | null; alerts: AlertRow[] }) {
  const { t } = useApp();
  const stops = ([origin, ...(route || []), t("Site")].filter(Boolean) as string[]).filter((s, i, a) => i === 0 || s !== a[i - 1]);
  if (stops.length < 2) return null;
  const hit = (s: string) => alerts.find((a) => a.status !== "handled" && String(a.message || "").toLowerCase().includes(s.toLowerCase()));
  return (
    <ol className="routestrip" aria-label={t("Route")}>
      {stops.map((s, i) => { const a = hit(s); return (
        <li key={`${s}-${i}`} className={a ? (a.severity >= 8 ? "bad" : "warn") : ""} title={a ? a.message : undefined}>
          {a ? <Icon name="alert" size={13} /> : <span className="dot" aria-hidden="true" />}{s}{a && <span className="sr-only"> ({t("Severity")} {a.severity})</span>}</li>); })}
    </ol>);
}

// ------------------------------------------------------------------ submittal split view (spec left, submittal right)
export function SubmittalSplit({ e }: { e: SubmittalEnvelope }) {
  const { t, project } = useApp();
  const r = e.result, src = Object.fromEntries(e.sources.map((s) => [s.id, s]));
  const [i, setI] = useState(0);
  const c = r.checks[i];
  if (!c) return null;
  const spec = src[c.spec_source_id ?? ""], sub = c.submittal_source_id ? src[c.submittal_source_id] : null;
  const v = verdict(c.verdict);
  const pane = (s: Evidence | undefined | null, label: string) => (
    <div className="card"><h3>{label}</h3>{s?.type === "document" && s.filename ? <PdfHighlight projectId={project?.id ?? ""} src={s} /> : <p className="muted">{t("Not stated in the document")}</p>}</div>);
  return (
    <div className="split">
      <div className="row"><label className="row u-gap-8">{t("Clause")}<select className="u-w-auto" aria-label={t("Clause")} value={i} onChange={(ev) => setI(+ev.target.value)}>
        {r.checks.map((x, k) => <option key={k} value={k}>{x.req_code} {humanize(x.parameter)}: {t(verdict(x.verdict).label)}</option>)}</select></label>
        <button className="ghost sm" disabled={i === 0} onClick={() => setI(i - 1)} aria-label={t("Previous clause")}><Icon name="chevronLeft" size={14} /></button>
        <button className="ghost sm" disabled={i >= r.checks.length - 1} onClick={() => setI(i + 1)} aria-label={t("Next clause")}><Icon name="chevronRight" size={14} /></button>
        <Chip label={t(v.label)} cls={v.tone} /></div>
      <div className="grid g2">{pane(spec, `${t("Your specification asks for")}: ${c.spec}`)}{pane(sub, `${t("The supplier offers")}: ${c.submittal || t("not stated")}`)}</div>
    </div>);
}

// ------------------------------------------------------------------ simple tabs
/** A tab: key, label, body, and optionally an icon and a count shown as a small badge. */
export type TabDef = [string, string, ReactNode, IconName?, number?];

export function Tabs({ tabs }: { tabs: TabDef[] }) {
  const { t } = useApp();
  const hash = useHash();                                   // a link like /package/?id=…#questions opens that tab
  const [picked, setCur] = useState<string | null>(null);
  const [seen, setSeen] = useState(hash);
  if (seen !== hash) { setSeen(hash); if (tabs.some(([k]) => k === hash)) setCur(hash); }   // a later hash change switches too
  const cur = picked ?? (tabs.some(([k]) => k === hash) ? hash : tabs[0][0]);
  return (
    <>
      <LineTabs label={t("Sections")} cur={cur} onPick={setCur} tabs={tabs.map(([key, label, , icon, count]) => ({ key, label, icon, count }))} />
      {tabs.map(([k, , body]) => <div key={k} role="tabpanel" id={`tabpanel-${k}`} aria-labelledby={`tab-${k}`} hidden={cur !== k} className="x-tabpanel">
        <DetailScope>{body}</DetailScope></div>)}
    </>);
}

// ------------------------------------------------------------------ package tabs: Questions, Documents
type Call = (fn: () => Promise<unknown>, msg: string) => Promise<void>;

function initials(name: string): string {
  return name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w.charAt(0).toUpperCase()).join("") || "?";
}

function AnswerForm({ c, call }: { c: Clarification; call: Call }) {
  const { t } = useApp();
  return (
    <form className="qa-form"
      onSubmit={(e) => { e.preventDefault(); const f = new FormData(e.currentTarget);
        call(() => api(`/clarifications/${c.id}`, { method: "PATCH", body: { answer: f.get("answer"), shared_with_all: !!f.get("all") } }), "Answer sent."); }}>
      <textarea name="answer" rows={2} required aria-label={t("Your answer")} placeholder={t("Type your answer…")} />
      <div className="row space"><label className="check"><input type="checkbox" name="all" />{t("Share with all suppliers")}</label>
        <button className="sm"><Icon name="send" size={13} />{t("Send answer")}</button></div></form>);
}

function QuestionThread({ c, call }: { c: Clarification; call: Call }) {
  const { t } = useApp();
  const fmt = useFmtDate();
  const who = c.vendor || t("Your note");
  return (
    <li className={`card pk-q ${c.answer ? "answered" : "open"}`}>
      <div className="pk-q-head"><span className={`pk-av ${c.vendor ? "hue-sky" : "hue-violet"}`} aria-hidden="true">{initials(who)}</span>
        <div className="grow u-min0"><b>{who}</b><div className="small muted">{fmt(c.created_at)}</div></div>
        <Chip label={t(c.answer ? "Answered" : "Waiting for your answer")} cls={c.answer ? "ok" : "warn"} /></div>
      <p className="pk-q-text">{c.question}</p>
      {c.answer ? <div className="pk-q-ans"><Icon name="checkCircle" size={15} /><div className="grow"><span>{c.answer}</span>
        {c.shared_with_all && <div><Chip label={t("Shared with all suppliers")} cls="info" /></div>}</div></div> : <AnswerForm c={c} call={call} />}
    </li>);
}

export function QuestionsTab({ pkgId, clar, invited, onChange }: { pkgId: string; clar: Clarification[]; invited: string[]; onChange: () => void }) {
  const { t, toast } = useApp();
  const call: Call = async (fn, msg) => { try { await fn(); toast(t(msg), "ok"); onChange(); } catch (e) { toast(errorText(e), "bad"); } };
  const open = clar.filter((c) => !c.answer).length;
  return (
    <div className="pk-qgrid">
      <section aria-labelledby="qa-h">
        <div className="pk-sec-h"><h2 id="qa-h">{t("Questions and answers")}</h2>
          <span className="small muted">{clar.length ? `${clar.length} ${t("in total")} · ${open} ${t("waiting for an answer")}` : t("Questions from suppliers, and notes you have added")}</span></div>
        {clar.length ? <ul className="pk-qs">{clar.map((c) => <QuestionThread key={c.id} c={c} call={call} />)}</ul>
          : <div className="card"><Empty icon="ask" tone="grey" title={t("No questions from suppliers yet.")}
            hint={t("When a supplier asks something through their bid link, it appears here for you to answer.")} /></div>}
      </section>
      <Panel icon="plus" tone="info" title={t("Add a question or notice")} sub={t("For example a change to the scope that every supplier should know about")}>
        <form id="addq" className="stack" onSubmit={(e) => { e.preventDefault(); const f = e.currentTarget, d = new FormData(f);
          call(async () => { await api(`/packages/${pkgId}/clarifications`, { method: "POST", body: { question: d.get("question"),
            answer: d.get("answer") || null, vendor: d.get("vendor") || null, shared_with_all: !!d.get("all") } }); f.reset(); }, "Saved."); }}>
          <label>{t("Question or notice")}<textarea name="question" rows={2} required minLength={3} /></label>
          <label>{t("Answer (optional)")}<textarea name="answer" rows={2} /></label>
          <label>{t("From supplier (optional)")}<select name="vendor"><option value="">{t("Your note")}</option>{invited.map((v) => <option key={v}>{v}</option>)}</select></label>
          <label className="check"><input type="checkbox" name="all" />{t("Share with all suppliers")}</label>
          <div><button><Icon name="check" size={15} />{t("Save")}</button></div></form>
      </Panel>
    </div>);
}

const KIND_ICON: Record<string, IconName> = { bid: "mail", spec: "book", specification: "book", submittal: "file", datasheet: "layers", schedule: "calendar" };

function DocCard({ d }: { d: DocRow }) {
  const { t } = useApp();
  const flagged = d.suspicious_content.length > 0;
  return (
    <li className="card pk-doc">
      <span className={`ptile ${d.kind === "bid" ? "accent" : d.kind?.startsWith("spec") ? "violet" : "teal"}`}><Icon name={KIND_ICON[d.kind] || "file"} size={18} /></span>
      <div className="u-min0 grow">
        <a className="pk-doc-n" href={`/api/v1/documents/${d.id}/file`} target="_blank" rel="noopener">{docName(d.filename)}<Icon name="external" size={12} /></a>
        <div className="small muted">{humanize(d.kind)} · {d.vendor_name || t("From your team")} · {d.pages != null ? `${d.pages} ${t(d.pages === 1 ? "page" : "pages")}` : t("Page count not known")}</div>
      </div>
      {flagged ? <span className="row u-gap-6"><Chip label={t("Hidden text ignored")} cls="warn" />
        <Tip text={t("This file contains text that tries to instruct the AI. It has been ignored and does not affect any result.")} /></span>
        : <Chip label={t("Safety check passed")} cls="ok" />}
    </li>);
}

export function FilesTab({ pkgId }: { pkgId: string }) {
  const { t, project, tick } = useApp();
  const [docs, err] = useLoad(() => api<DocRow[]>(`/projects/${project?.id ?? ""}/documents`), [project?.id, tick]);
  if (err) return <div className="card badbox">{errorText(err)}</div>;
  const mine = (docs || []).filter((d) => d.package_id === pkgId);
  return (
    <section aria-labelledby="docs-h">
      <div className="pk-sec-h"><h2 id="docs-h">{t("Documents")}</h2>
        <span className="small muted">{t("Every file received for this package. Each one is checked for hidden instructions aimed at the AI.")}</span></div>
      {mine.length ? <ul className="pk-docs">{mine.map((d) => <DocCard key={d.id} d={d} />)}</ul>
        : <div className="card"><Empty icon="file" tone="grey" title={t("No files for this package yet.")} /></div>}
    </section>);
}

// ------------------------------------------------------------------ settings: alert preferences
export function PreferencesCard() {
  const { t, project, toast } = useApp();
  const [st, err, reload] = useLoad(() => api<SettingsResponse>(`/settings${project ? `?project_id=${project.id}` : ""}`), [project?.id]);
  if (err) return <div className="card badbox">{errorText(err)}</div>;
  if (!st) return <div className="sk sk-220" />;
  const p = st.preferences || {}, ps = st.project?.settings || {};
  return (
    <form id="prefs" className="set-form" onSubmit={async (e) => {
      e.preventDefault(); const f = new FormData(e.currentTarget);
      const prefs: Record<string, unknown> = { "notify.min_severity": +String(f.get("sev")), "notify.daily_digest": !!f.get("digest") };
      if (f.get("quiet")) prefs["notify.quiet_hours"] = f.get("quiet");
      const body: Record<string, unknown> = { preferences: prefs };
      if (project) { body.project_id = project.id; body.project_settings = { "leadtime.buffer_days": +String(f.get("buffer")), "watch.min_alert_severity": +String(f.get("minsev")) }; }
      try { await api("/settings", { method: "PATCH", body }); toast(t("Saved."), "ok"); reload(); } catch (er) { toast(errorText(er), "bad"); }
    }}>
      <div className="set-row"><div className="set-l"><b>{t("Tell me about alerts from")}</b><span>{t("Severity runs from 1 (minor) to 10 (critical). Lower numbers mean more messages.")}</span></div>
        <select name="sev" defaultValue={String(p["notify.min_severity"] ?? 8)}
          aria-label={t("Alert me from severity")}>{[3, 5, 7, 8, 9, 10].map((n) => <option key={n} value={n}>{t("Severity")} {n} {t("and above")}</option>)}</select></div>
      <div className="set-row"><div className="set-l"><b>{t("Quiet hours")}</b><span>{t("No SMS or calls during these hours. Example: 22:00-07:00")}</span></div>
        <input name="quiet" pattern="([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d" placeholder="22:00-07:00" defaultValue={String(p["notify.quiet_hours"] ?? "")} aria-label={t("Quiet hours")} /></div>
      <div className="set-row"><div className="set-l"><b>{t("Daily summary email")}</b><span>{t("One email each morning with everything that changed.")}</span></div>
        <label className="switch"><input type="checkbox" name="digest" defaultChecked={!!p["notify.daily_digest"]} aria-label={t("Daily summary email")} /><span /></label></div>
      {project && <>
        <div className="set-sub">{t("For this project")}: {project.name}</div>
        <div className="set-row"><div className="set-l"><b>{t("Safety margin on delivery dates")}</b><span>{t("Extra days added to every forecast, to be on the safe side.")}</span></div>
          <input name="buffer" type="number" min={0} max={120} defaultValue={Number(ps["leadtime.buffer_days"] ?? 0)} aria-label={t("Safety margin in days")} /></div>
        <div className="set-row"><div className="set-l"><b>{t("Create route alerts from")}</b><span>{t("World events below this severity are logged but do not raise an alert.")}</span></div>
          <select name="minsev" defaultValue={String(ps["watch.min_alert_severity"] ?? 8)}
            aria-label={t("Project alerts from severity")}>{[3, 5, 7, 8, 9, 10].map((n) => <option key={n} value={n}>{t("Severity")} {n} {t("and above")}</option>)}</select></div></>}
      <div className="set-actions"><button><Icon name="check" size={15} />{t("Save preferences")}</button></div>
    </form>);
}
