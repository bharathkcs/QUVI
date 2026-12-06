"use client";
/** Models & data: how each assistant decides and what it reads, the trained prediction models with their headline quality
 *  figure and known limits, the language AI provider, where data goes, and the monthly spending cap. */
import { useApp } from "@/lib/app";
import { ASSISTANTS, humanize } from "@/lib/humanize";
import type { AiModels, MlModel, RoleModel } from "@/lib/models";
import { Icon } from "../icons";
import { Chip, Panel } from "../ui";
import { AGENT_FACTS, GovData, pct } from "./data";
import { useProviderText } from "./overview";

const MODEL_INFO: Record<string, [string, string]> = {
  lead_time: ["Manufacturing time", "Predicts a realistic range for how long manufacturing will take."],
  vendor_risk_rank: ["Supplier risk", "Ranks suppliers by risk. The final label always comes from fixed rules."],
  price_anomaly: ["Unusual prices", "Flags bid prices that look out of line with similar packages."],
  item_matcher: ["Item matching", "Matches the same item across specs, schedules and bids."],
  event_severity: ["World event severity", "Scores how serious a news event is for your routes."],
  clause_classifier: ["Spec clause types", "Sorts specification clauses by type."],
};
const share = (x: number | undefined): number => Math.round((x ?? 0) * 100);
const HEADLINE: Record<string, (m: Record<string, number>) => [number, string]> = {
  lead_time: (m) => [share(m.coverage_p10_p90), "of real outcomes fell inside its range"],
  vendor_risk_rank: (m) => [share(m.high_risk_recall), "of high-risk suppliers found"],
  price_anomaly: (m) => [share(m.test_precision), "of its flags were real anomalies"],
  item_matcher: (m) => [share(m.f1), "matching accuracy"],
  event_severity: (m) => [share(m.within_1_reworded_A ?? m.within_1), "within one point on new wording"],
  clause_classifier: (m) => [share(m.macro_f1_reworded_A ?? m.test_macro_f1), "accuracy on new wording"],
};
const ROLE: Record<string, string> = { REASONING: "Writing answers and recommendations", EXTRACTION: "Reading documents",
  FAST: "Rewording questions", VISION: "Reading scanned pages", JUDGE: "Double-checking answers" };

function HowTheyDecide() {
  const { t } = useApp();
  return (
    <Panel icon="sliders" tone="accent" title={t("How each assistant decides")} sub={t("Fixed rules make every final call. Models only rank, predict or flag.")} flush>
      <div className="tablewrap" tabIndex={0}><table className="dt"><thead><tr><th>{t("Assistant")}</th><th>{t("Decides with")}</th><th>{t("Reads")}</th><th>{t("Prediction model")}</th></tr></thead>
        <tbody>{Object.entries(AGENT_FACTS).map(([code, f]) => (
          <tr key={code}><td><span className={`mx-who hue-${f.hue}`}><span className="gv-gi"><Icon name={f.icon} size={14} /></span><b>{t(ASSISTANTS[code]?.name || code)}</b></span></td>
            <td className="small">{t(f.decides)}</td><td className="small muted">{t(f.reads)}</td>
            <td>{f.model ? <Chip label={t(MODEL_INFO[f.model]?.[0] || humanize(f.model))} cls="nodot info" /> : <span className="small muted">{t("Rules and simulation only")}</span>}</td></tr>))}</tbody></table></div>
    </Panel>);
}

function ModelCard({ k, m }: { k: string; m: MlModel }) {
  const { t } = useApp();
  const info = MODEL_INFO[k] || [humanize(k), ""];
  const head = HEADLINE[k]?.(m.metrics || {});
  return (
    <li className={`mx-card ${m.active ? "on" : "off"}`}>
      <div className="mx-top"><b>{t(info[0])}</b><Chip label={m.active ? t("In use") : t("Standing by: rules used instead")} cls={m.active ? "ok" : "grey"} /></div>
      <p className="small muted">{t(info[1])}</p>
      {head && <div className="mx-score"><b>{head[0]}%</b><span className="small">{t(head[1])}</span>
        <div className="mx-meter" aria-hidden="true"><span style={{ width: `${head[0]}%` }} /></div></div>}
      <details><summary className="small">{t("Known limits")}</summary><p className="small muted">{Array.isArray(m.limitations) ? m.limitations.join(" ") : m.limitations || t("None recorded")}</p></details>
    </li>);
}

function LanguageAI({ d }: { d: GovData }) {
  const { t } = useApp();
  const ai: AiModels = d.ai || {};
  const p = useProviderText(d);
  const roles = Object.entries(ai.roles || {}) as [string, RoleModel][];
  const spent = Number(ai.spent_usd_month || 0);
  const used = ai.budget_usd ? pct(spent, ai.budget_usd) : 0;
  return (
    <Panel icon="bot" title={t("Language AI")} sub={t("The AI that reads documents and writes answers")}>
      <div className={`notice ${ai.llm_configured ? "info" : "ok"}`}><Icon name={p.icon} size={18} /><span><b>{t(p.title)}</b> {t(p.body)}</span></div>
      {ai.llm_configured && roles.length > 0 && <table className="dt u-mt-12"><thead><tr><th>{t("Used for")}</th><th>{t("Model")}</th><th>{t("Ready")}</th></tr></thead><tbody>
        {roles.map(([k, r]) => <tr key={k}><td>{t(ROLE[k] || humanize(k))}</td><td className="small">{(ai.mode === "local" ? r.local : r.cloud) || t("Not set")}</td>
          <td><Chip label={r.available ? t("Ready") : t("Not available")} cls={r.available ? "ok" : "grey"} /></td></tr>)}</tbody></table>}
      <div className="mx-budget"><div className="mx-top"><b>{t("Monthly AI spending")}</b><span className="small muted">USD {spent.toFixed(2)} {ai.budget_usd ? `${t("of")} USD ${ai.budget_usd}` : t("spent")}</span></div>
        <div className="mx-meter" aria-hidden="true"><span style={{ width: `${Math.min(100, used)}%` }} /></div>
        <p className="small muted">{ai.budget_usd ? t("At the cap, the app switches to checked rules only, so nothing stops working.") : t("No cap is needed while no AI provider is connected: checked rules cost nothing.")}</p></div>
    </Panel>);
}

function DataFlow() {
  const { t } = useApp();
  const steps: [string, string][] = [["Your documents", "Stored in this system, per project"], ["Hidden-text scan", "Instructions aimed at the AI are removed"],
    ["Assistants", "Rules and models work on the text"], ["Source check", "Every fact is matched to its line"], ["You decide", "Nothing is awarded without a person"]];
  return (
    <Panel icon="database" tone="info" title={t("Where your data goes")} sub={t("Every result is saved with its inputs, sources and cost, and kept for the life of the project.")}>
      <ol className="mx-flow">{steps.map(([a, b], i) => <li key={a}><span className="mx-n">{i + 1}</span><b>{t(a)}</b><span className="small muted">{t(b)}</span></li>)}</ol>
    </Panel>);
}

export function Models({ d }: { d: GovData }) {
  const { t } = useApp();
  const models = Object.entries(d.ai?.ml_models || {}).filter(([k]) => !k.startsWith("calibrator_")) as [string, MlModel][];
  return (
    <>
      <DataFlow />
      <div className="grid g2 u-align-start">
        <LanguageAI d={d} />
        <Panel icon="trend" tone="info" title={t("Prediction models")} sub={t("Trained on past orders. Each must pass quality checks before it is used.")}>
          <ul className="mx-grid">{models.map(([k, m]) => <ModelCard key={k} k={k} m={m} />)}</ul>
        </Panel>
      </div>
      <HowTheyDecide />
    </>);
}
