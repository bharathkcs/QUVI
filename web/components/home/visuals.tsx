"use client";
/** Home delivery-risk card: one donut of all equipment by its chance of arriving late; each band opens the filtered tracker. */
import type { ItemRow } from "@/lib/models";
import { useApp } from "@/lib/app";
import { Donut } from "../charts";
import { NoneRow, Section } from "../x";
import { RISK_PARTS, RiskBand } from "./insights";

export function RiskCard({ its, mix }: { its: ItemRow[]; mix: Record<RiskBand, number> }) {
  const { t } = useApp();
  const parts = RISK_PARTS.map((p) => ({ key: p.key, label: t(p.label), value: mix[p.key], color: p.color, href: `/items/?risk=${p.key}` }));
  return (
    <Section id="w-risk" className="hm-card hue-rose" title={t("Delivery risk")} total={its.length} href="/items/" viewLabel={`${t("Open the equipment tracker")} (${its.length})`}>
      {its.length ? <div className="hm-risk"><Donut parts={parts} center={its.length} sub={t("items")} label={t("Delivery risk")} size={140} /></div>
        : <NoneRow text={t("No equipment yet. Add items to see their delivery risk.")} />}
    </Section>);
}
