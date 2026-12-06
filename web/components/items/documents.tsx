"use client";
/** Supplier documents: a score of clauses met, the problems as clear cards (what you asked for, what was offered, a
 *  link to the line), then every clause in a table or side by side, and the clause-by-clause evidence matrix. */
import { useRef, useState } from "react";
import { api, beacon, errorText } from "@/lib/api";
import { useApp } from "@/lib/app";
import type { Evidence, ItemDetail, SubmittalCheck, SubmittalEnvelope } from "@/lib/models";
import { submittalState, verdict } from "@/lib/humanize";
import { Donut, Segment } from "../charts";
import { ClauseMatrixPanel } from "../clauses";
import { Icon } from "../icons";
import { Chip, Empty, Panel, SourceCell, useOpenSource } from "../ui";
import { SubmittalSplit } from "../views/extra";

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

function IssueCard({ c, src }: { c: SubmittalCheck; src: Record<string, Evidence> }) {
  const { t } = useApp();
  const open = useOpenSource();
  const v = verdict(c.verdict);
  const ref = src[c.submittal_source_id ?? ""] || src[c.spec_source_id ?? ""];
  return (
    <li className={`it-issue ${v.tone}`}>
      <div className="it-issue-head"><span className="mono small muted">{c.req_code}</span><b>{c.parameter}</b><Chip label={t(v.label)} cls={v.tone} /></div>
      <div className="it-issue-cmp">
        <div><span>{t("You asked for")}</span><b>{c.spec || t("Not specified")}</b></div>
        <Icon name="arrowRight" size={15} />
        <div><span>{t("Supplier offers")}</span><b>{c.submittal || t("Not stated")}</b></div>
      </div>
      {c.rule && <p className="small muted u-m0">{c.rule}</p>}
      {ref && <button type="button" className="ghost sm" onClick={() => open(ref)}><Icon name="file" size={13} />{t("See the line in the document")}</button>}
    </li>);
}

function ChecksTable({ e }: { e: SubmittalEnvelope }) {
  const { t } = useApp();
  const open = useOpenSource();
  const src = Object.fromEntries(e.sources.map((s) => [s.id, s]));
  return (
    <div className="tablewrap" tabIndex={0}><table className="dt it-checks"><thead><tr><th>{t("Clause")}</th>
      <th>{t("Your spec requires")}</th><th>{t("Supplier states")}</th><th>{t("Result")}</th></tr></thead><tbody>
      {e.result.checks.map((c, i) => { const v = verdict(c.verdict); return (
        <tr key={i} className={`row-${v.tone}`}><td><span className="mono small muted">{c.req_code}</span> {c.parameter}</td>
          <SourceCell sid={c.spec_source_id} attr="ssrc" title={t("See it in the specification")} onOpen={() => open(src[c.spec_source_id ?? ""])}>
            {c.spec || <span className="na">{t("Not specified")}</span>}</SourceCell>
          <SourceCell sid={c.submittal_source_id} title={t("See it in the supplier document")} onOpen={() => open(src[c.submittal_source_id ?? ""])}>
            {c.submittal || <span className="na">{t("Not stated")}</span>}</SourceCell>
          <td><Chip label={t(v.label)} cls={v.tone} />{c.rule && <div className="small muted">{c.rule}</div>}</td></tr>); })}</tbody></table></div>);
}

function Gaps({ e }: { e: SubmittalEnvelope }) {
  const { t } = useApp();
  const r = e.result;
  if (!r.not_in_submittal.length && !r.not_in_spec.length && !r.comment_draft.length) return null;
  return (
    <div className="grid g2 u-align-start">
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
  const [split, setSplit] = useState(false);
  const src = Object.fromEntries(e.sources.map((s) => [s.id, s]));
  const issues = e.result.checks.filter((c) => c.verdict !== "COMPLIES");
  return (
    <div className="stack">
      <Score e={e} />
      {issues.length > 0 && <section aria-label={t("What needs fixing")}><h3 className="it-h">{t("What needs fixing")} <span className="muted">({issues.length})</span></h3>
        <ul className="it-issues">{issues.map((c, i) => <IssueCard key={i} c={c} src={src} />)}</ul></section>}
      <Gaps e={e} />
      <Panel icon="layers" title={t("Every clause")} flush sub={t("Select a value to see the exact line in the document")}
        extra={<button className="ghost sm" id="split-toggle" aria-pressed={split} onClick={() => setSplit(!split)}>
          <Icon name={split ? "items" : "grid"} size={14} />{t(split ? "Table view" : "Compare documents side by side")}</button>}>
        {split ? <div className="it-split"><SubmittalSplit e={e} /></div> : <ChecksTable e={e} />}</Panel>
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
