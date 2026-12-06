"use client";
/** Audit trail: every saved AI result, newest first, searchable and filterable, each openable to its full record
 *  (inputs, sources, confidence, model, cost, time). */
import { useCallback, useEffect, useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import { assistantName, confidenceWord, docName, humanize, plain, runStatus, subjectLabel } from "@/lib/humanize";
import type { RunRow, RunsPage } from "@/lib/models";
import { Icon } from "../icons";
import { Column, DataTable, Hi } from "../table";
import { Empty } from "../ui";
import { Badge, toneOf } from "../x";

/** The full record of one AI result, shown inline under its log row: summary, inputs, model, cost, timing, sources. */
function RunDetail({ id }: { id: string }) {
  const { t } = useApp();
  const [r] = useLoad(() => api<RunRow>(`/runs/${id}`), [id]);
  if (!r) return <div className="sk sk-70" />;
  const env = r.envelope || {}, m = env.run_meta || {};
  const conf = confidenceWord(env.confidence);
  const sources = env.sources || [];
  const models: string[] = m.models || [];
  return (
    <div className="stack">
      <dl className="gv-kv">
        <dt>{t("Record id")}</dt><dd className="mono">{r.id}</dd>
        <dt>{t("When")}</dt><dd className="mono">{new Date(r.started_at).toLocaleString()}</dd>
        <dt>{t("Started by")}</dt><dd>{humanize(r.trigger)}</dd>
        <dt>{t("Result")}</dt><dd>{plain(env.summary)}</dd>
        {env.handoff_reason && <><dt>{t("Why a person is needed")}</dt><dd>{env.handoff_reason}</dd></>}
        <dt>{t("Confidence")}</dt><dd>{t(conf.label)}</dd>
        <dt>{t("Worked out by")}</dt><dd>{models.length ? models.join(", ") : t("Checked rules (no AI provider)")}</dd>
        <dt>{t("Version")}</dt><dd className="mono">{env.agent_version || t("Not recorded")}</dd>
        <dt>{t("Cost")}</dt><dd className="mono">USD {(m.cost_usd || 0).toFixed(4)}</dd>
        <dt>{t("Time taken")}</dt><dd className="mono">{r.latency_ms ?? m.latency_ms ?? 0} ms</dd>
      </dl>
      {(env.warnings || []).length > 0 && <><h3>{t("Warnings")}</h3><ul>{(env.warnings ?? []).map((w: string) => <li key={w}>{w}</li>)}</ul></>}
      {sources.length > 0 && <><h3>{t("Sources")} ({sources.length})</h3><ol className="src-list">{sources.map((s) => <li key={s.id}>
        <b>{s.type === "document" ? `${docName(s.filename)}, ${t("page")} ${s.page}` : t("Saved result")}</b>{s.quote && <q>{s.quote}</q>}</li>)}</ol></>}
    </div>);
}

interface AuditState { key: string; rows: RunRow[]; next: string | null; err: string }

/** Audit records for the current project and agent filter, newest request wins; `loadMore` appends the next page. */
function useAuditRows(agent: string) {
  const { project, tick } = useApp();
  const projectId = project?.id ?? "";
  const key = `${projectId}|${agent}|${tick}`;
  const [res, setRes] = useState<AuditState | null>(null);
  const [more, setMore] = useState(false);
  const fetchRuns = useCallback((cursor?: string | null) => {
    const q = new URLSearchParams({ project_id: projectId, limit: "200" });
    if (agent) q.set("agent", agent);
    if (cursor) q.set("cursor", cursor);
    return api<RunsPage>(`/runs?${q}`);
  }, [projectId, agent]);
  useEffect(() => {
    let live = true;
    fetchRuns().then((r) => { if (live) setRes({ key, rows: r.items, next: r.next_cursor ?? null, err: "" }); })
      .catch((e) => { if (live) setRes((old) => ({ key, rows: old?.rows ?? [], next: old?.next ?? null, err: errorText(e) })); });
    return () => { live = false; };
  }, [key, fetchRuns]);
  const loadMore = async () => {
    if (!res?.next) return;
    setMore(true);
    try {
      const r = await fetchRuns(res.next);
      setRes((old) => (old && old.key === key ? { ...old, rows: [...old.rows, ...r.items], next: r.next_cursor ?? null, err: "" } : old));
    } catch (e) { setRes((old) => (old ? { ...old, err: errorText(e) } : old)); } finally { setMore(false); }
  };
  return { rows: res?.rows ?? [], next: res?.next ?? null, err: res?.err ?? "", busy: more || res?.key !== key, loadMore };
}

export function Audit({ agent, setAgent }: { agent: string; setAgent: (a: string) => void }) {
  const { t } = useApp();
  const { rows, next, err, busy, loadMore } = useAuditRows(agent);
  const cols: Column<RunRow>[] = [
    { key: "when", header: t("Timestamp"), cell: (r) => <span className="nowrap mono">{r.started_at.replace("T", " ").slice(0, 19)}</span>, sort: (r) => r.started_at, text: (r) => r.started_at },
    { key: "who", header: t("Assistant"), filter: (r) => assistantName(r.agent), sort: (r) => assistantName(r.agent), text: (r) => assistantName(r.agent),
      cell: (r, q) => <span className="nowrap strong"><Hi text={assistantName(r.agent)} q={q} /></span> },
    { key: "subj", header: t("Worked on"), sort: (r) => r.subject, text: (r) => subjectLabel(r.subject), cell: (r, q) => <Hi text={subjectLabel(r.subject)} q={q} /> },
    { key: "sum", header: t("Result"), text: (r) => plain(r.summary), cell: (r, q) => <span className="clamp2"><Hi text={plain(r.summary)} q={q} /></span> },
    { key: "st", header: t("Outcome"), filter: (r) => t(runStatus(r.status).label), sort: (r) => r.status, text: (r) => runStatus(r.status).label,
      tip: t("Completed: finished on its own. Needs your review: handed to a person. Missing information: could not run without more data."),
      cell: (r) => { const s = runStatus(r.status); return <Badge tone={toneOf(s.tone)}>{t(s.label)}</Badge>; } },
  ];
  return (
    <>
      {agent && <div className="notice info"><Icon name="filter" size={16} /><span>{t("Showing only")} <b>{assistantName(agent)}</b>
        </span><button className="subtle sm" onClick={() => setAgent("")}>{t("Show all assistants")}</button></div>}
      {err && <div className="card badbox" role="alert">{err}</div>}
      <div className="x-card">
        {!rows.length && busy ? <div className="sk sk-260" role="status" aria-label={t("Loading…")} /> :
          <DataTable rows={rows} columns={cols} rowKey={(r) => r.id} searchText={(r) => `${assistantName(r.agent)} ${subjectLabel(r.subject)} ${r.summary}`}
            searchPlaceholder={t("Search the audit log")} initialSort={{ key: "when", dir: "desc" }} exportName="ai-audit-log" noun="records"
            facets={[{ key: "ok", label: "Finished alone", test: (r) => r.status === "ok" }, { key: "human", label: "Left to a person", test: (r) => r.status === "needs_human" },
              { key: "missing", label: "Needed more data", test: (r) => r.status === "insufficient_data" }]}
            expand={(r) => <RunDetail id={r.id} />}
            empty={<Empty icon="history" tone="grey" title={t("No AI activity recorded yet.")} />} />}
        {next && <div className="panel-foot u-jc-center">
          <button className="ghost" id="more" disabled={busy} onClick={loadMore}>
            <Icon name="download" size={16} />{busy ? t("Loading…") : `${t("Load older records")} (${rows.length} ${t("loaded")})`}</button></div>}
      </div>
    </>);
}

