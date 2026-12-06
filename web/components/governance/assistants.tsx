"use client";
/** AI assistants for the Controls tab: one table row per assistant with how it decides, how often it ran in this
 *  project, how those runs ended and when it last ran, plus a link to its rows in the activity log. */
import { useApp } from "@/lib/app";
import { agoWords, ASSISTANTS } from "@/lib/humanize";
import type { RunRow } from "@/lib/models";
import { Icon } from "../icons";
import { NoneRow } from "../x";
import { AGENT_FACTS, pct, statsByAgent } from "./data";

export function Assistants({ runs, onHistory }: { runs: RunRow[]; onHistory: (code: string) => void }) {
  const { t, agents } = useApp();
  const stats = statsByAgent(runs);
  if (!agents.length) return <NoneRow text={t("No assistants are set up for this project.")} />;
  return (
    <div className="tablewrap" tabIndex={0}>
      <table className="x-table gv-asst">
        <thead><tr><th>{t("Assistant")}</th><th>{t("Decides with")}</th><th className="num">{t("Runs")}</th>
          <th className="num">{t("On its own")}</th><th className="num">{t("To a person")}</th><th>{t("Last run")}</th><th /></tr></thead>
        <tbody>{agents.map((a) => {
          const f = AGENT_FACTS[a.code];
          const s = stats[a.code];
          return (
            <tr key={a.code}>
              <td><span className={`gv-who hue-${f?.hue ?? "iris"}`}><span className="gv-gi"><Icon name={f?.icon ?? "bot"} size={14} /></span>
                <b>{t(ASSISTANTS[a.code]?.name || a.name)}</b>{a.mode === "paused" && <span className="small muted"> · {t("Paused")}</span>}</span></td>
              <td className="small">{f ? t(f.decides) : ""}</td>
              <td className="num">{s?.runs ?? 0}</td>
              <td className="num">{s?.runs ? `${pct(s.ok, s.runs)}%` : "—"}</td>
              <td className="num">{s?.human ?? 0}</td>
              <td className="nowrap small">{agoWords(s?.last)}</td>
              <td className="num">{s?.runs ? <button className="ghost sm" onClick={() => onHistory(a.code)}><Icon name="history" size={13} />{t("Activity")}</button> : null}</td>
            </tr>);
        })}</tbody>
      </table>
    </div>);
}
