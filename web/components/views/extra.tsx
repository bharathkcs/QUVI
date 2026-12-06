"use client";
/** Shared pieces used by several pages: route strip, spec-vs-submittal split view, simple tabs, the package
 *  Questions and Documents tabs, the AI budget banner, the mobile bottom bar and the alert preferences form. */
import { ReactNode, useEffect, useState } from "react";
import { api, errorText, inr } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import { useHash } from "@/lib/hooks";
import { docName, humanize, verdict } from "@/lib/humanize";
import { Icon, IconName } from "../icons";
import { Chip, Empty, Panel, PdfHighlight, Tip, useFmtDate } from "../ui";
import { Badge, DetailScope, LineTabs, Section } from "../x";
import { DocPage } from "../evidence";
import { usePaged } from "../table";
import { announceTab } from "../assistant/page-tab";
import type { SettingsResponse, AlertRow, Clarification, Evidence, DocRow, LevelingEnvelope, SubmittalEnvelope } from "@/lib/models";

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
  useEffect(() => { announceTab(cur); }, [cur]);                // the assistant suggests questions about this tab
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

function AddQuestion({ pkgId, invited, call }: { pkgId: string; invited: string[]; call: Call }) {
  const { t } = useApp();
  return (
    <Panel icon="plus" tone="info" title={t("Add a question or notice")} sub={t("For example a change to the scope that every supplier should know about")}>
      <form id="addq" className="qa-add" onSubmit={(e) => { e.preventDefault(); const f = e.currentTarget, d = new FormData(f);
        call(async () => { await api(`/packages/${pkgId}/clarifications`, { method: "POST", body: { question: d.get("question"),
          answer: d.get("answer") || null, vendor: d.get("vendor") || null, shared_with_all: !!d.get("all") } }); f.reset(); }, "Saved."); }}>
        <label>{t("Question or notice")}<textarea name="question" rows={2} required minLength={3} /></label>
        <label>{t("Answer (optional)")}<textarea name="answer" rows={2} /></label>
        <label>{t("From supplier (optional)")}<select name="vendor"><option value="">{t("Your note")}</option>{invited.map((v) => <option key={v}>{v}</option>)}</select></label>
        <div className="qa-add-foot"><label className="check"><input type="checkbox" name="all" />{t("Share with all suppliers")}</label>
          <button><Icon name="check" size={15} />{t("Save")}</button></div>
      </form>
    </Panel>);
}

export function QuestionsTab({ pkgId, clar, invited, onChange }: { pkgId: string; clar: Clarification[]; invited: string[]; onChange: () => void }) {
  const { t, toast } = useApp();
  const call: Call = async (fn, msg) => { try { await fn(); toast(t(msg), "ok"); onChange(); } catch (e) { toast(errorText(e), "bad"); } };
  const open = clar.filter((c) => !c.answer).length;
  return (
    <div className="x-stack">
      <section className="x-card qa-list" aria-labelledby="qa-h">
        <div className="pk-sec-h"><h2 id="qa-h">{t("Questions and answers")}</h2>
          <span className="small muted">{clar.length ? `${clar.length} ${t("in total")} · ${open} ${t("waiting for an answer")}` : t("Questions from suppliers, and notes you have added")}</span></div>
        {clar.length ? <ul className="pk-qs">{clar.map((c) => <QuestionThread key={c.id} c={c} call={call} />)}</ul>
          : <Empty icon="ask" tone="grey" title={t("No questions from suppliers yet.")}
            hint={t("When a supplier asks something through their bid link, it appears here for you to answer.")} />}
      </section>
      <AddQuestion pkgId={pkgId} invited={invited} call={call} />
    </div>);
}

const KIND_ICON: Record<string, IconName> = { bid: "mail", spec: "book", specification: "book", submittal: "file", datasheet: "layers", schedule: "calendar" };
const kindHue = (k: string) => (k === "bid" ? "iris" : k?.startsWith("spec") ? "violet" : k === "schedule" ? "amber" : "teal");

/** A plain-words summary of what a file contains, from what the comparison read out of it. */
function docSummary(d: DocRow, lev: LevelingEnvelope | null, t: (k: string) => string, money: (n: number | null) => string): string[] {
  const pages = d.pages != null ? `${d.pages} ${t(d.pages === 1 ? "page" : "pages")}` : t("an unknown number of pages");
  const lines = [`${t("A")} ${humanize(d.kind).toLowerCase()} ${t("from")} ${d.vendor_name || t("your team")}, ${pages}.`];
  const v = d.kind === "bid" ? lev?.result.vendors.find((x) => x.vendor === d.vendor_name) : undefined;
  if (v) {
    lines.push(`${t("It quotes")} ${money(v.quoted_total)}${v.delivery_weeks ? ` ${t("with delivery in")} ${v.delivery_weeks} ${t("weeks")}` : ""}.`);
    if (v.adders.length) lines.push(`${t("Left out of the price and added to compare fairly")}: ${v.adders.map((a) => a.scope).join(", ")}.`);
    if (v.conditions.length) lines.push(`${t("Terms stated")}: ${v.conditions.slice(0, 3).map((c) => c.text).join("; ")}.`);
  } else if (d.kind?.startsWith("spec")) lines.push(t("Your requirements for this package. Every bid and datasheet is checked against it."));
  lines.push(d.suspicious_content.length ? t("It contains hidden text aimed at the AI. That text was ignored and does not affect any result.")
    : t("No hidden instructions were found in it."));
  return lines;
}

function DocViewer({ d }: { d: DocRow }) {
  const { t } = useApp();
  const [page, setPage] = useState(1);
  const last = d.pages || 1;
  return (
    <div className="doc-view">
      <div className="doc-view-bar">
        <button type="button" className="ghost sm icon-only" disabled={page <= 1} onClick={() => setPage(page - 1)} aria-label={t("Previous page")}><Icon name="chevronLeft" size={14} /></button>
        <span className="small">{t("Page")} {page} {t("of")} {last}</span>
        <button type="button" className="ghost sm icon-only" disabled={page >= last} onClick={() => setPage(page + 1)} aria-label={t("Next page")}><Icon name="chevronRight" size={14} /></button>
        <a className="btn ghost sm grow-r" href={`/api/v1/documents/${d.id}/file`} target="_blank" rel="noopener">{t("Open the original file")}<Icon name="external" size={12} /></a>
      </div>
      <DocPage docId={d.id} page={page} boxes={[]} alt={`${t("Page")} ${page}, ${docName(d.filename)}`} />
    </div>);
}

function DocDetail({ d, lev }: { d: DocRow; lev: LevelingEnvelope | null }) {
  const { t } = useApp();
  const [view, setView] = useState(false);
  return (
    <div className="doc-detail">
      <div className="doc-sum"><span className="ai-av" aria-hidden="true"><Icon name="sparkles" size={14} /></span>
        <div className="grow">{docSummary(d, lev, t, (n) => (n == null ? t("no total") : inr(n))).map((l) => <p key={l}>{l}</p>)}</div>
        <button type="button" aria-expanded={view} onClick={() => setView(!view)}><Icon name={view ? "eyeOff" : "eye"} size={14} />{t(view ? "Hide document" : "View document")}</button></div>
      {view && <DocViewer d={d} />}
    </div>);
}

function DocLine({ d, lev, open, toggle }: { d: DocRow; lev: LevelingEnvelope | null; open: boolean; toggle: () => void }) {
  const { t } = useApp();
  const flagged = d.suspicious_content.length > 0;
  return (
    <>
      <tr className={`clickable ${open ? "open" : ""}`} onClick={toggle}>
        <td><span className="pk2-who"><span className={`doc-ic hue-${kindHue(d.kind)}`}><Icon name={KIND_ICON[d.kind] || "file"} size={15} /></span>
          <b className="u-min0">{docName(d.filename)}</b></span></td>
        <td>{humanize(d.kind)}</td>
        <td>{d.vendor_name || <span className="muted">{t("Your team")}</span>}</td>
        <td className="num tnum">{d.pages ?? "—"}</td>
        <td>{flagged ? <span className="row u-gap-6"><Badge tone="attn">{t("Hidden text ignored")}</Badge>
          <Tip text={t("This file contains text that tries to instruct the AI. It has been ignored and does not affect any result.")} /></span>
          : <Badge tone="ok">{t("Safety check passed")}</Badge>}</td>
        <td className="exp"><button type="button" className="ghost sm icon-only" aria-expanded={open} aria-label={`${t(open ? "Hide details" : "Show details")}: ${docName(d.filename)}`}
          onClick={(e) => { e.stopPropagation(); toggle(); }}><Icon name={open ? "chevronUp" : "chevronDown"} size={15} /></button></td>
      </tr>
      {open && <tr className="detail-row"><td colSpan={6}><DocDetail d={d} lev={lev} /></td></tr>}
    </>);
}

export function FilesTab({ pkgId, lev = null }: { pkgId: string; lev?: LevelingEnvelope | null }) {
  const { t, project, tick } = useApp();
  const [docs, err] = useLoad(() => api<DocRow[]>(`/projects/${project?.id ?? ""}/documents`), [project?.id, tick]);
  const [open, setOpen] = useState<string | null>(null);
  const mine = (docs || []).filter((d) => d.package_id === pkgId);
  const { slice, pager } = usePaged(mine, 10, "documents");
  if (err) return <div className="card badbox">{errorText(err)}</div>;
  return (
    <Section title={t("Documents")} total={mine.length} extra={<span className="small muted">{t("Select a file to see what it contains, then view it.")}</span>}>
      {mine.length ? <><table className="x-table pk2-docs">
        <thead><tr><th>{t("File")}</th><th>{t("Type")}</th><th>{t("From")}</th><th className="num">{t("Pages")}</th><th>{t("Safety check")}</th>
          <th className="exp"><span className="sr-only">{t("Details")}</span></th></tr></thead>
        <tbody>{slice.map((d) => <DocLine key={d.id} d={d} lev={lev} open={open === d.id} toggle={() => setOpen(open === d.id ? null : d.id)} />)}</tbody>
      </table>{pager}</> : <Empty icon="file" tone="grey" title={t("No files for this package yet.")} />}
    </Section>);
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
