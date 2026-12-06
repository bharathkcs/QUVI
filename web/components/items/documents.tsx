"use client";
/** Supplier documents: a score of clauses met, the problems as clear cards (what you asked for, what was offered, a
 *  link to the line), then every clause in one searchable table (filter by status, open a row for the detail), and the
 *  clause-by-clause evidence matrix. */
import { useRef } from "react";
import { api, beacon, errorText } from "@/lib/api";
import { useApp } from "@/lib/app";
import type { Evidence, ItemDetail, SubmittalCheck, SubmittalEnvelope } from "@/lib/models";
import { submittalState, verdict } from "@/lib/humanize";
import { Donut, Segment } from "../charts";
import { ClauseMatrixPanel } from "../clauses";
import { Icon, IconName } from "../icons";
import { Chip, Empty, Panel, useOpenSource } from "../ui";
import { Column, DataTable, Hi, usePaged } from "../table";

const GROUPS: { key: string; label: string; color: string; test: (v: string) => boolean }[] = [
  { key: "met", label: "Meets spec", color: "var(--c-green)", test: (v) => v === "COMPLIES" },
  { key: "dev", label: "Does not meet spec", color: "var(--c-rose)", test: (v) => v === "DEVIATES" },
  { key: "miss", label: "Not stated", color: "var(--c-amber)", test: (v) => v === "MISSING" || v === "NOT_STATED" },
  { key: "check", label: "Check manually", color: "var(--c-sky)", test: (v) => v === "NEEDS_REVIEW" || v === "UNCLEAR" },
];

function Score({ e }: { e: SubmittalEnvelope }) {
  const { t } = useApp();
  const r = e.result, overall = submittalState(r.overall);
  const parts: Segment[] = GROUPS.map((g) => ({ key: g.key, label: t(g.label), color: g.color, value: r.checks.filter((c) => g.test(c.verdict)).length }));
  const met = parts[0].value;
  return (
    <div className={`card it-docscore ${overall.tone}`}>
      <Donut parts={parts} center={`${met}/${r.checks.length}`} sub={t("clauses met")} label={t("Supplier document against your specification")} size={124} />
      <div className="it-docscore-text">
        <Chip label={t(overall.label)} cls={overall.tone} />
        <h3>{overall.tone === "ok" ? t("The supplier's document meets your specification") : t("The supplier's document needs changes before approval")}</h3>
        <p className="muted small u-m0">{e.summary.replace(/^[^:]*:\s*/, "")}</p>
      </div>
    </div>);
}

function IssuesTable({ issues, src }: { issues: SubmittalCheck[]; src: Record<string, Evidence> }) {
  const { t } = useApp();
  const open = useOpenSource();
  const { slice, pager } = usePaged(issues, 10, "issues");
  return (
    <Panel icon="alert" tone="warn" title={t("What needs fixing")} extra={<span className="pill">{issues.length}</span>} flush>
      <table className="x-table it-issue-t">
        <thead><tr><th>{t("Clause")}</th><th>{t("You asked for")}</th><th>{t("Supplier offers")}</th><th>{t("Result")}</th><th className="num"><span className="sr-only">{t("Source")}</span></th></tr></thead>
        <tbody>{slice.map((c, i) => { const v = verdict(c.verdict); const ref = src[c.submittal_source_id ?? ""] || src[c.spec_source_id ?? ""]; return (
          <tr key={`${c.req_code}-${i}`}><td><span className="mono small muted">{c.req_code}</span> <b>{c.parameter}</b>{c.rule && <span className="pk2-sub">{c.rule}</span>}</td>
            <td>{c.spec || <span className="na">{t("Not specified")}</span>}</td><td>{c.submittal || <span className="na">{t("Not stated")}</span>}</td>
            <td><Chip label={t(v.label)} cls={v.tone} /></td>
            <td className="num">{ref && <button type="button" className="ghost sm" onClick={() => open(ref)}><Icon name="file" size={13} />{t("See the line")}</button>}</td></tr>); })}</tbody>
      </table>
      {pager}
    </Panel>);
}

type ClauseStatus = "match" | "dev" | "miss" | "check";
const STATUS: Record<ClauseStatus, { label: string; hue: string; icon: IconName }> = {
  match: { label: "Matches", hue: "green", icon: "checkCircle" }, dev: { label: "Deviates", hue: "rose", icon: "xCircle" },
  miss: { label: "Missing", hue: "amber", icon: "alert" }, check: { label: "Check manually", hue: "sky", icon: "help" },
};
const statusOf = (v: string): ClauseStatus =>
  v === "COMPLIES" ? "match" : v === "DEVIATES" ? "dev" : v === "MISSING" || v === "NOT_STATED" ? "miss" : "check";

interface ClauseRow { c: SubmittalCheck; i: number; st: ClauseStatus }

function StatusPill({ st }: { st: ClauseStatus }) {
  const { t } = useApp();
  const s = STATUS[st];
  return <span className={`dc-pill hue-${s.hue}`}><Icon name={s.icon} size={13} />{t(s.label)}</span>;
}

function useClauseColumns(): Column<ClauseRow>[] {
  const { t } = useApp();
  return [
    { key: "clause", header: t("Clause / requirement"), sort: (r) => r.c.req_code || r.c.parameter, text: (r) => `${r.c.req_code ?? ""} ${r.c.parameter}`,
      cell: (r, q) => <div className={`dc-clause hue-${STATUS[r.st].hue}`}><span className="mono small muted">{r.c.req_code}</span><b><Hi text={r.c.parameter} q={q} /></b></div> },
    { key: "spec", header: t("What the spec asks"), text: (r) => r.c.spec || "",
      cell: (r, q) => r.c.spec ? <Hi text={r.c.spec} q={q} /> : <span className="na">{t("Not specified")}</span> },
    { key: "offer", header: t("What the supplier offered"), text: (r) => r.c.submittal || "",
      cell: (r, q) => r.c.submittal ? <span className={r.st === "dev" ? "dc-off bad" : "dc-off"}><Hi text={r.c.submittal} q={q} /></span> : <span className="na">{t("Not stated")}</span> },
    { key: "status", header: t("Status"), sort: (r) => ["dev", "miss", "check", "match"].indexOf(r.st), text: (r) => STATUS[r.st].label,
      cell: (r) => <StatusPill st={r.st} /> },
  ];
}

/** The detail under a clause row: the rule applied, both values side by side, and links to the exact lines. */
function ClauseDetail({ r, src }: { r: ClauseRow; src: Record<string, Evidence> }) {
  const { t } = useApp();
  const open = useOpenSource();
  const spec = src[r.c.spec_source_id ?? ""], sub = src[r.c.submittal_source_id ?? ""];
  return (
    <div className={`dc-detail hue-${STATUS[r.st].hue}`}>
      <div className="dc-cmp">
        <div><span>{t("Your specification")}</span><b>{r.c.spec || t("Not specified")}</b>
          {spec && <button type="button" className="ghost sm" data-ssrc={r.c.spec_source_id} onClick={() => open(spec)}><Icon name="file" size={13} />{t("See it in the specification")}</button>}</div>
        <Icon name="arrowRight" size={16} />
        <div className="dc-cmp-off"><span>{t("Supplier document")}</span><b>{r.c.submittal || t("Not stated")}</b>
          {sub && <button type="button" className="ghost sm" data-src={r.c.submittal_source_id} onClick={() => open(sub)}><Icon name="file" size={13} />{t("See it in the supplier document")}</button>}</div>
      </div>
      <p className="small u-m0"><StatusPill st={r.st} /> {r.c.rule ? <>{t("Rule applied")}: {r.c.rule}</> : t("No rule recorded for this clause.")}</p>
    </div>);
}

function ChecksTable({ e }: { e: SubmittalEnvelope }) {
  const { t } = useApp();
  const src = Object.fromEntries(e.sources.map((s) => [s.id, s]));
  const rows: ClauseRow[] = e.result.checks.map((c, i) => ({ c, i, st: statusOf(c.verdict) }));
  const cols = useClauseColumns();
  return (
    <DataTable rows={rows} columns={cols} rowKey={(r) => `${r.c.req_code ?? ""}-${r.i}`} pageSize={10} noun="clauses"
      searchText={(r) => `${r.c.req_code ?? ""} ${r.c.parameter} ${r.c.spec ?? ""} ${r.c.submittal ?? ""}`} searchPlaceholder={t("Search clause or value")}
      initialSort={{ key: "status", dir: "asc" }}
      facets={(Object.keys(STATUS) as ClauseStatus[]).map((k) => ({ key: k, label: STATUS[k].label, test: (r: ClauseRow) => r.st === k }))}
      expand={(r) => <ClauseDetail r={r} src={src} />} />);
}

function Gaps({ e }: { e: SubmittalEnvelope }) {
  const { t } = useApp();
  const r = e.result;
  if (!r.not_in_submittal.length && !r.not_in_spec.length && !r.comment_draft.length) return null;
  return (
    <div className="it-gaps-2">
      {(r.not_in_submittal.length > 0 || r.not_in_spec.length > 0) && <div className="card it-gaps">
        {r.not_in_submittal.length > 0 && <><h3><Icon name="alert" size={14} /> {t("Missing from the supplier's document")}</h3>
          <div className="it-tags">{r.not_in_submittal.map((x) => <span key={x} className="chip warn">{x}</span>)}</div></>}
        {r.not_in_spec.length > 0 && <><h3><Icon name="info" size={14} /> {t("Offered but not in your specification")}</h3>
          <div className="it-tags">{r.not_in_spec.map((x) => <span key={x} className="chip info">{x}</span>)}</div></>}</div>}
      {r.comment_draft.length > 0 && <div className="card it-draft"><h3><Icon name="mail" size={14} /> {t("Draft reply to the supplier")}</h3>
        <textarea rows={6} aria-label="Draft response" defaultValue={r.comment_draft.join("\n")} /></div>}
    </div>);
}

function SubmittalBody({ e }: { e: SubmittalEnvelope }) {
  const { t } = useApp();
  const src = Object.fromEntries(e.sources.map((s) => [s.id, s]));
  const issues = e.result.checks.filter((c) => c.verdict !== "COMPLIES");
  return (
    <div className="stack">
      <Score e={e} />
      {issues.length > 0 && <IssuesTable issues={issues} src={src} />}
      <Gaps e={e} />
      <Panel icon="layers" title={t("Every clause")} flush className="dc-panel" extra={<span className="pill">{e.result.checks.length}</span>}
        sub={t("Open a row to compare both documents and see the exact lines")}>
        <ChecksTable e={e} /></Panel>
    </div>);
}

export function DocumentsTab({ it, reload, tick }: { it: ItemDetail; reload: () => void; tick: number }) {
  const { t, toast } = useApp();
  const fileRef = useRef<HTMLInputElement>(null);
  const upload = async (file: File | undefined) => {
    if (!file) return; const fd = new FormData(); fd.append("file", file);
    try { await api(`/items/${it.id}/submittals`, { method: "POST", body: fd }); beacon("file_upload"); toast(t("Document uploaded and checked."), "ok"); reload(); }
    catch (e) { toast(errorText(e), "bad"); }
  };
  return (
    <div className="stack">
      <div className="it-tabbar">
        <p className="muted small u-m0">{t("The supplier's technical document (submittal), checked clause by clause against your specification.")}</p>
        <input ref={fileRef} type="file" id="subf" accept=".pdf" aria-label="Submittal PDF" hidden onChange={(e) => upload(e.target.files?.[0])} />
        <button className="ghost sm" id="subup" onClick={() => fileRef.current?.click()}><Icon name="upload" size={14} />{t("Upload a new version")}</button></div>
      {it.submittal ? <SubmittalBody e={it.submittal} /> : <div className="card"><Empty icon="file" tone="grey" title={t("No supplier document checked yet.")}
        hint={t("Upload the supplier's submittal (PDF) to check it against your specification.")} /></div>}
      {it.submittal && <details className="it-more" id="evidence-matrix">
        <summary><Icon name="scan" size={15} />{t("Show the evidence behind every clause")}<Icon name="chevronDown" size={14} /></summary>
        <ClauseMatrixPanel itemId={it.id} tick={tick} /></details>}
    </div>);
}
