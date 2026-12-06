"use client";
/** Controls (approvers and owners only): the safeguards in place with their evidence, the assistants, the models and
 *  AI spending, and the safety tests. Each is one compact table in its own section. */
import { useApp } from "@/lib/app";
import { Badge, Section } from "../x";
import { Assistants } from "./assistants";
import { GovData, TabKey } from "./data";
import { Models } from "./models";
import { ControlsTable, useGuards } from "./overview";
import { Safety } from "./safety";

export function Controls({ d, go, onHistory }: { d: GovData; go: (k: TabKey) => void; onHistory: (code: string) => void }) {
  const { t } = useApp();
  const guards = useGuards(d, go);
  return (
    <div className="x-stack">
      <Section title={t("Controls in place")} extra={<Badge tone="ok">{guards.length} {t("of")} {guards.length} {t("on")}</Badge>}><ControlsTable guards={guards} /></Section>
      <Section title={t("AI assistants")}><Assistants runs={d.runs.items || []} onHistory={onHistory} /></Section>
      <Section title={t("Models and spending")}><Models d={d} /></Section>
      <Section title={t("Safety tests")}><Safety docs={d.docs} /></Section>
    </div>);
}
