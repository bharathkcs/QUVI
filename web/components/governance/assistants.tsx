"use client";
/** AI assistants: one card per assistant, in plain words: what it does, how it decides, what it reads, how often it ran
 *  and how those runs ended, how it scored on sealed tests, its latest result and a link to its history. */
import { useEffect, useState } from "react";
import { useApp } from "@/lib/app";
import { agentStatus, agoWords, ASSISTANTS, plain } from "@/lib/humanize";
import type { RunRow } from "@/lib/models";
import { Icon } from "../icons";
import { Chip, Empty } from "../ui";
import { AGENT_FACTS, AgentStat, median, pct, statsByAgent } from "./data";

interface Tested { met: number; total: number }
interface RawMetric { label?: string; now?: number | null; target?: string; lower_is_better?: boolean }

const onTarget = (m: RawMetric): boolean => {
  const target = Number(m.target);
  if (m.now == null || m.target === "" || m.target == null || Number.isNaN(target)) return false;
  return m.lower_is_better ? m.now <= target : m.now >= target;
};

/** Sealed-test results per assistant from /proof.json ("A3 wrong winners" belongs to A3). Missing file: no figures. */
function useTested(): Record<string, Tested> {
  const [res, setRes] = useState<Record<string, Tested>>({});
  useEffect(() => {
    let live = true;
    fetch("/proof.json").then((r) => (r.ok ? r.json() : Promise.reject(new Error("none")))).then((p: { metrics?: RawMetric[] }) => {
      const out: Record<string, Tested> = {};
      for (const m of p.metrics ?? []) {
        const code = /^(A\d)\b/.exec(m.label || "")?.[1];
        if (!code || m.target === "" || m.target == null) continue;
        const x = (out[code] ||= { met: 0, total: 0 });
        x.total += 1; if (onTarget(m)) x.met += 1;
      }
      if (live) setRes(out);
    }).catch(() => { /* test figures are optional */ });
    return () => { live = false; };
  }, []);
  return res;
}

function Mix({ s }: { s: AgentStat }) {
  const { t } = useApp();
  const parts: [number, string, string][] = [[s.ok, "ok", "finished alone"], [s.human, "human", "left to a person"], [s.missing, "missing", "needed more data"], [s.failed, "failed", "failed"]];
  return (
    <div className="ag-mix">
      <div className="gv-bar sm" aria-hidden="true">{parts.filter(([n]) => n > 0).map(([n, c]) => <span key={c} className={c} style={{ flexGrow: n }} />)}</div>
      <div className="small muted">{parts.filter(([n]) => n > 0).map(([n, , l]) => `${n} ${t(l)}`).join(" · ")}</div>
    </div>);
}

interface CardProps { code: string; name: string; status: string; mode: string; latest?: string | null; s?: AgentStat; tested?: Tested; onHistory: () => void }

function AgentCard({ code, name, status, mode, latest, s, tested, onHistory }: CardProps) {
  const { t } = useApp();
  const f = AGENT_FACTS[code];
  const st = agentStatus(status);
  const ms = median(s?.latency ?? []);
  return (
    <article className={`ag-card hue-${f?.hue ?? "iris"}`} aria-label={t(name)}>
      <header><span className="ag-ic"><Icon name={f?.icon ?? "bot"} size={19} /></span>
        <div className="grow u-min0"><h3>{t(name)}</h3><p className="small muted">{t(ASSISTANTS[code]?.does || "")}</p></div>
        <Chip label={mode === "paused" ? t("Paused") : t(st.label)} cls={mode === "paused" ? "grey" : st.tone} /></header>
      <dl className="ag-figs">
        <div><dt>{t("Times used")}</dt><dd>{s?.runs ?? 0}</dd></div>
        <div><dt>{t("Finished alone")}</dt><dd>{s?.runs ? `${pct(s.ok, s.runs)}%` : t("Not yet")}</dd></div>
        <div><dt>{t("Sealed tests on target")}</dt><dd>{tested ? `${tested.met} / ${tested.total}` : t("Not measured")}</dd></div>
        <div><dt>{t("Typical time")}</dt><dd>{ms != null ? `${ms} ms` : t("Not yet")}</dd></div>
      </dl>
      {s && s.runs > 0 && <Mix s={s} />}
      {f && <ul className="ag-how"><li><Icon name="sliders" size={13} /><span><b>{t("Decides with")}:</b> {t(f.decides)}</span></li>
        <li><Icon name="database" size={13} /><span><b>{t("Reads")}:</b> {t(f.reads)}</span></li></ul>}
      <div className="ag-latest"><span className="small muted">{t("Latest result")} · {agoWords(s?.last)}</span>
        <p>{plain(latest) || t("It has not been needed in this project yet.")}</p></div>
      <footer><button className="ghost sm" onClick={onHistory}><Icon name="history" size={13} />{t("See its history")}</button></footer>
    </article>);
}

export function Assistants({ runs, onHistory }: { runs: RunRow[]; onHistory: (code: string) => void }) {
  const { t, agents } = useApp();
  const stats = statsByAgent(runs);
  const tested = useTested();
  if (!agents.length) return <div className="card"><Empty icon="bot" tone="grey" title={t("No assistants are set up for this project.")} /></div>;
  return (
    <div className="ag-grid">
      {agents.map((a) => <AgentCard key={a.code} code={a.code} name={ASSISTANTS[a.code]?.name || a.name} status={a.status} mode={a.mode}
        latest={a.message || a.last_run?.summary} s={stats[a.code]} tested={tested[a.code]} onHistory={() => onHistory(a.code)} />)}
    </div>);
}
