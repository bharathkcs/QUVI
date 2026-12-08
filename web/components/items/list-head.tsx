"use client";
/** Equipment tracker header: title and one plain sentence, plus the delivery-risk bands the table filters use. */
import { useApp } from "@/lib/app";
import type { ItemRow } from "@/lib/models";
import { Icon } from "../icons";

export type Band = "late" | "watch" | "ok" | "none";
export const bandOf = (i: { risk?: { p_late: number } | null }): Band => (!i.risk ? "none" : i.risk.p_late >= 0.6 ? "late" : i.risk.p_late >= 0.3 ? "watch" : "ok");
export const BAND: Record<Band, [string, string]> = { late: ["Likely late", "bad"], watch: ["At risk", "warn"], ok: ["On track", "ok"], none: ["No estimate yet", "grey"] };

/** Title and one plain sentence. The delivery-risk bar and the facts row were removed (owner review 2026-12-08):
 *  the table's own filters (Likely late, At risk, On track, No estimate) do the same job. */
export function ItemsHeader({ its }: { its: ItemRow[] }) {
  const { t } = useApp();
  const late = its.filter((i) => bandOf(i) === "late").length;
  return (
    <header className="ith2">
      <div className="ith2-top">
        <span className="ith2-ic" aria-hidden="true"><Icon name="box" size={18} /></span>
        <div className="u-min0"><h1>{t("Equipment tracker")}</h1>
          <p>{late ? <><b>{late}</b> {t(late === 1 ? "item is likely to arrive late." : "items are likely to arrive late.")}</> : t("Nothing is likely to arrive late.")}{" "}
            {t("Where each item is, when it arrives and whether its documents are approved.")}</p></div>
      </div>
    </header>);
}
