"use client";
/** J-04: the proof page. Reads the proof file written by scripts/eval_all.py (E-05): GET /api/v1/proof, falling back to
 *  the static /proof.json. Every missing value is shown as "Not generated yet": nothing here is invented, and where the
 *  baseline still wins, it says so. */
import { Fragment, ReactNode, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useApp } from "@/lib/app";
import { humanize } from "@/lib/humanize";
import { Proof, ProofMetric, ProofSuite } from "@/lib/types";
import { Icon } from "../icons";
import { Empty, PageHead, Panel, Skeleton } from "../ui";

type Load = { state: "loading" } | { state: "error"; message: string } | { state: "ok"; proof: Proof };

const SUITE_LABELS: Record<string, string> = {
  corrupted_claims: "Corrupted claims are caught",
  compromised_model: "A compromised model cannot do harm",
  a7_hand_case: "Delivery risk matches a hand-worked case",
  replay: "The sample project reproduces exactly",
};

const isNum = (x: unknown): x is number => typeof x === "number" && Number.isFinite(x);
const present = (x: unknown): boolean => x !== null && x !== undefined && x !== "" && x !== "—" && x !== "-";
/** A number, or a numeric string as written by eval_all.py ("0", "1.0"); anything else (a sentence target) is null. */
const asNum = (x: unknown): number | null => (isNum(x) ? x : typeof x === "string" && x.trim() !== "" && Number.isFinite(Number(x)) ? Number(x) : null);
const isProof = (x: unknown): x is Proof => !!x && typeof x === "object" && "status" in x;

async function fetchProof(): Promise<Proof> {
  try {
    const p = await api<unknown>("/proof");
    if (isProof(p)) return p;
  } catch { /* fall back to the static file */ }
  const r = await fetch("/proof.json", { cache: "no-store" });
  if (!r.ok) throw new Error(`proof.json: HTTP ${r.status}`);
  const data: unknown = await r.json();
  if (!isProof(data)) throw new Error("proof.json has no status field");
  return data;
}

function Missing() {
  const { t } = useApp();
  return <span className="muted">{t("Not generated yet")}</span>;
}

/** Any JSON value as short text. */
const text = (v: unknown): string => (typeof v === "object" && v !== null ? JSON.stringify(v) : String(v));

function Val({ v, suffix = "" }: { v: unknown; suffix?: string }) {
  if (!present(v)) return <Missing />;
  return <>{isNum(v) ? v.toLocaleString() : text(v)}{suffix}</>;
}

function Verdict({ ok, yes, no }: { ok: boolean; yes: string; no: string }) {
  const { t } = useApp();
  return ok ? <span className="chip nodot ok"><Icon name="check" size={12} />{t(yes)}</span>
    : <span className="chip nodot warn"><Icon name="alert" size={12} />{t(no)}</span>;
}

function MetricRow({ m }: { m: ProofMetric }) {
  const { t } = useApp();
  const now = asNum(m.now), target = asNum(m.target), shown = m.target;
  const meets = now != null && target != null && m.lower_is_better != null ? (m.lower_is_better ? now <= target : now >= target) : null;
  return (
    <tr>
      <th scope="row">{m.label || humanize(m.metric)}{m.set && <span className="small muted"> · {m.set}</span>}
        {m.lower_is_better != null && <span className="small muted"> ({t(m.lower_is_better ? "lower is better" : "higher is better")})</span>}</th>
      <td className="num">{present(shown) ? text(shown) : <span className="na">{t("Not measured")}</span>}</td>
      <td className="num"><Val v={m.first_run} /></td>
      <td className="num"><Val v={m.now} /></td>
      <td>{meets == null ? <span className="na">{t("No target set")}</span> : <Verdict ok={meets} yes="Meets the target" no="Misses the target" />}</td>
    </tr>);
}

function Metrics({ rows }: { rows: ProofMetric[] }) {
  const { t } = useApp();
  if (!rows.length) return <Empty icon="gauge" tone="grey" title={t("Not generated yet")} hint={t("Run scripts/eval_all.py to produce the scores.")} />;
  return (
    <div className="tablewrap" tabIndex={0}><table className="dt">
      <caption className="sr-only">{t("Scores on the sealed blind sets: target, first run and now")}</caption>
      <thead><tr><th scope="col">{t("Metric")}</th><th scope="col" className="num">{t("Target")}</th><th scope="col" className="num">{t("First run")}</th>
        <th scope="col" className="num">{t("Now")}</th><th scope="col">{t("Against the target")}</th></tr></thead>
      <tbody>{rows.map((m) => <MetricRow key={`${m.set}-${m.metric}`} m={m} />)}</tbody>
    </table></div>);
}

function Suites({ suites }: { suites: Record<string, ProofSuite> }) {
  const { t } = useApp();
  const keys = Object.keys(suites);
  if (!keys.length) return <Missing />;
  return (
    <div className="tablewrap" tabIndex={0}><table className="dt">
      <caption className="sr-only">{t("Proof test suites")}</caption>
      <thead><tr><th scope="col">{t("Suite")}</th><th scope="col">{t("Result")}</th><th scope="col" className="num">{t("Passed")}</th>
        <th scope="col" className="num">{t("Failed")}</th><th scope="col" className="num">{t("Skipped")}</th><th scope="col" className="num">{t("Seconds")}</th></tr></thead>
      <tbody>{keys.map((k) => { const s = suites[k]; return (
        <tr key={k}><th scope="row">{t(SUITE_LABELS[k] || humanize(k))}{s.file && <div className="small muted mono">{s.file}</div>}</th>
          <td>{s.status === "pass" ? <Verdict ok yes="Passed" no="" /> : s.status === "fail" || s.status === "error"
            ? <span className="chip nodot bad"><Icon name="xCircle" size={12} />{t(s.status === "fail" ? "Failed" : "Error")}</span>
            : <span className="chip nodot grey"><Icon name="help" size={12} />{t(humanize(s.status || "unknown"))}</span>}</td>
          <td className="num"><Val v={s.passed} />{isNum(s.tests) && <span className="muted"> / {s.tests}</span>}</td>
          <td className="num"><Val v={s.failed} /></td><td className="num"><Val v={s.skipped} /></td><td className="num"><Val v={s.seconds} /></td></tr>); })}</tbody>
    </table></div>);
}

function Kv({ obj }: { obj?: Record<string, unknown> | null }) {
  const entries = Object.entries(obj || {});
  if (!entries.length) return <Missing />;
  return <dl className="kv">{entries.map(([k, v]) => <Fragment key={k}><dt>{humanize(k)}</dt><dd className="mono proof-hash">{text(v)}</dd></Fragment>)}</dl>;
}

function Fig({ label, children }: { label: string; children: ReactNode }) {
  return <div><dt>{label}</dt><dd>{children}</dd></div>;
}

function ProofBody({ p }: { p: Proof }) {
  const { t } = useApp();
  const notYet = p.status !== "generated";
  const wins = (p.baseline_still_wins || []).map(text);
  const how = Array.isArray(p.how_we_test) ? p.how_we_test.map(text) : present(p.how_we_test) ? [text(p.how_we_test)] : [];
  return (
    <>
      {notYet && (
        <div className="notice warn" role="status" id="proof-status">
          <Icon name="alert" size={16} />
          <span><b>{t("Not generated yet.")}</b> {t("This page shows the placeholder file. The real numbers come from scripts/eval_all.py.")}
            {p.note && <span className="block small">{p.note}</span>}</span>
        </div>)}
      <dl className="facts proof-facts">
        <Fig label={t("Generated")}><Val v={p.generated_on} /></Fig>
        <Fig label={t("AI mode during the run")}><Val v={p.llm_mode} /></Fig>
        <Fig label={t("Cost per run")}>{isNum(p.cost_per_run_usd) ? `USD ${p.cost_per_run_usd.toFixed(2)}` : <Missing />}</Fig>
        <Fig label={t("Blind run")}><Val v={p.blind_run} /></Fig>
        <Fig label={t("Lead time beats 'trust the quote'")}>{typeof p.a5_beats_quote === "boolean"
          ? <Verdict ok={p.a5_beats_quote} yes="Yes" no="No: the baseline is used" /> : <Missing />}</Fig>
      </dl>
      <Panel icon="gauge" title={t("Scores: first run and now")} sub={t("First-run scores are never overwritten. Where the baseline still wins, it says so.")} flush>
        <Metrics rows={p.metrics || []} />
        {present(p.a5_method) && <p className="small muted panel-foot">{t("Lead-time method used")}: {text(p.a5_method)}</p>}
      </Panel>
      <Panel icon="alert" tone="warn" title={t("Where the baseline still wins")} id="baseline-wins">
        {notYet ? <Missing /> : wins.length ? <ul>{wins.map((w) => <li key={w}>{w}</li>)}</ul> : <p className="muted">{t("Nothing on the measured metrics.")}</p>}
      </Panel>
      <Panel icon="shield" title={t("Proof suites")} sub={t("Planted wrong citations, a hostile model, a hand-worked case and the sample project rebuild.")} flush>
        <Suites suites={p.suites || {}} />
      </Panel>
      <div className="grid g2 u-align-start">
        <Panel icon="lock" title={t("Sealed blind sets")} sub={t("Made by a different generator; the hashes prove they did not change after the first run.")}>
          <Kv obj={p.seals} /></Panel>
        <Panel icon="history" title={t("Sample project")} sub={t("How the sample project is prepared so it opens instantly.")}>
          <Kv obj={p.recorded_run} /></Panel>
      </div>
      <Panel icon="book" title={t("How we test")}>
        {how.length ? <ul>{how.map((h) => <li key={h}>{h}</li>)}</ul> : <Missing />}
      </Panel>
    </>
  );
}

export function ProofView() {
  const { t } = useApp();
  const [load, setLoad] = useState<Load>({ state: "loading" });
  useEffect(() => {
    let live = true;
    fetchProof()
      .then((proof) => { if (live) setLoad({ state: "ok", proof }); })
      .catch((e: unknown) => { if (live) setLoad({ state: "error", message: e instanceof Error ? e.message : String(e) }); });
    return () => { live = false; };
  }, []);
  return (
    <>
      <PageHead icon="checkCircle" title={t("Proof")} sub={t("How well each agent does on test sets it never saw, and what a run costs.")} />
      {load.state === "loading" && <Skeleton rows={2} height={160} />}
      {load.state === "error" && (
        <div className="card badbox" role="alert">
          <Empty icon="alert" tone="bad" title={t("Not generated yet")} hint={`${t("The proof file could not be read.")} ${load.message}`} /></div>)}
      {load.state === "ok" && <ProofBody p={load.proof} />}
    </>
  );
}
