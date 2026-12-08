"use client";
/** TRACK03 Step 6: the supplier's pre-qualification scorecard, shown inside the supplier row (no drawer). Five areas,
 *  each pass / flag / fail / not checked, with the evidence, the source, when it was checked and why. Mock data says so. */
import { useApp } from "@/lib/app";
import { humanize } from "@/lib/humanize";
import type { Scorecard, ScorecardArea } from "@/lib/models";
import { Badge } from "../x";

type Tone = "ok" | "attn" | "crit" | "neutral";
const LOOK: Record<string, [string, Tone]> = {
  pass: ["Pass", "ok"], flag: ["Check", "attn"], fail: ["Fail", "crit"], not_checked: ["Not checked", "neutral"],
};

function verdict(status: string, t: (s: string) => string) {
  const [label, tone] = LOOK[status] || [humanize(status), "neutral"];
  return <Badge tone={tone}>{t(label)}</Badge>;
}

/** One area as a line (name, result, why); opening it shows the evidence, the source and when it was checked. */
function Area({ area, a }: { area: string; a: ScorecardArea }) {
  const { t } = useApp();
  const src = a.sources[0]?.name || t("No source");
  return (
    <li><details className="scl-item">
      <summary><b className="scl-name">{t(humanize(area))}</b>{verdict(a.status, t)}<span className="scl-why">{a.reason}</span></summary>
      <div className="scl-body">
        {a.evidence.length ? <ul className="score-ev">{a.evidence.map((e) => <li key={e}>{e}</li>)}</ul> : <p className="u-m0">{t("Nothing could be checked for this area.")}</p>}
        <p className="scl-meta">{t("Source")}: {a.source_url && /^https?:/.test(a.source_url)
          ? <a href={a.source_url} target="_blank" rel="noopener noreferrer">{src}</a> : src}
          {a.checked_at ? <> · {t("Checked")} {a.checked_at.slice(0, 16).replace("T", " ")}</> : null}</p>
      </div></details></li>);
}

export function ScorecardTable({ card }: { card: Scorecard }) {
  const { t } = useApp();
  return (
    <div className="scorecard">
      <div className="score-head">
        <span>{t("Pre-qualification")}: {verdict(card.overall, t)}</span>
        <span className="small">{t("Confidence")} {Math.round(card.confidence * 100)}%</span>
        <span className={`small score-mode ${card.mode}`}>{t(card.label)}</span>
      </div>
      <ul className="scl">{Object.entries(card.areas).map(([area, a]) => <Area key={area} area={area} a={a} />)}</ul>
    </div>);
}
