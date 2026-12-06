"use client";
/** Models & spending for the Controls tab: which language AI is connected and what it has cost this month, then one
 *  table row per trained prediction model with what it does, whether it is in use, its headline quality figure and its
 *  known limits. */
import { useApp } from "@/lib/app";
import { humanize } from "@/lib/humanize";
import type { MlModel } from "@/lib/models";
import { Icon } from "../icons";
import { Badge } from "../x";
import { GovData, pct } from "./data";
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

export function Models({ d }: { d: GovData }) {
  const { t } = useApp();
  const ai = d.ai || {};
  const p = useProviderText(d);
  const spent = Number(ai.spent_usd_month || 0);
  const models = Object.entries(ai.ml_models || {}).filter(([k]) => !k.startsWith("calibrator_")) as [string, MlModel][];
  return (
    <>
      <p className="gv-line1"><Icon name={p.icon} size={15} /><span><b>{t(p.title)}</b> · {t("This month")}: USD {spent.toFixed(2)}
        {ai.budget_usd ? ` ${t("of")} USD ${ai.budget_usd} (${pct(spent, ai.budget_usd)}%)` : ` · ${t("no cap needed while no AI provider is connected")}`}</span></p>
      {models.length > 0 && <div className="tablewrap" tabIndex={0}>
        <table className="x-table">
          <thead><tr><th>{t("Prediction model")}</th><th>{t("What it does")}</th><th>{t("Status")}</th><th>{t("Quality")}</th><th>{t("Known limits")}</th></tr></thead>
          <tbody>{models.map(([k, m]) => {
            const info = MODEL_INFO[k] || [humanize(k), ""];
            const head = HEADLINE[k]?.(m.metrics || {});
            const limits = Array.isArray(m.limitations) ? m.limitations.join(" ") : m.limitations;
            return (
              <tr key={k}>
                <td className="strong nowrap">{t(info[0])}</td>
                <td className="small">{t(info[1])}</td>
                <td><Badge tone={m.active ? "ok" : "neutral"}>{t(m.active ? "In use" : "Standing by")}</Badge></td>
                <td className="small">{head ? <><b>{head[0]}%</b> {t(head[1])}</> : <span className="muted">{t("Not measured")}</span>}</td>
                <td className="small muted">{limits || t("None recorded")}</td>
              </tr>);
          })}</tbody>
        </table>
      </div>}
    </>);
}
