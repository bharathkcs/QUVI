/** Home page numbers: the delivery-risk bands of the equipment, worked out from whatever items the project has. */
import type { ItemRow } from "@/lib/models";

/** Rows per list card on the home page; "View all" opens the full list. */
export const HOME_ROWS = 3;

export type RiskBand = "late" | "watch" | "ok" | "none";
export const bandOf = (i: { risk?: { p_late: number } | null }): RiskBand =>
  !i.risk ? "none" : i.risk.p_late >= 0.6 ? "late" : i.risk.p_late >= 0.3 ? "watch" : "ok";

/** Status colours (reserved for state) with their word; the legend always shows the word and the count. */
export const RISK_PARTS: { key: RiskBand; label: string; color: string }[] = [
  { key: "late", label: "Likely late", color: "var(--c-rose)" },
  { key: "watch", label: "At risk", color: "var(--c-amber)" },
  { key: "ok", label: "On track", color: "var(--c-green)" },
  { key: "none", label: "No estimate yet", color: "var(--line-2)" },
];

export function riskMix(its: ItemRow[]): Record<RiskBand, number> {
  return its.reduce((m, i) => ({ ...m, [bandOf(i)]: m[bandOf(i)] + 1 }), { late: 0, watch: 0, ok: 0, none: 0 } as Record<RiskBand, number>);
}
