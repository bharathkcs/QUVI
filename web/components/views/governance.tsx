"use client";
/** AI governance console: overview of the safeguards, the assistants, a full audit trail, red-team safety tests and the
 *  models and data in use. Each tab lives in components/governance/. */
import Link from "next/link";
import { ReactNode, useState } from "react";
import { useApp, useLoad } from "@/lib/app";
import type { IconName } from "../icons";
import { ErrorCard, Skeleton } from "../ui";
import { DetailScope, LineTabs, PageTitle } from "../x";
import { Assistants } from "../governance/assistants";
import { Audit } from "../governance/audit";
import { loadGov, TabKey } from "../governance/data";
import { Models } from "../governance/models";
import { Overview } from "../governance/overview";
import { Safety } from "../governance/safety";

const TABS: [TabKey, string, IconName][] = [["overview", "Overview", "shield"], ["audit", "Audit log", "history"], ["assistants", "AI assistants", "bot"],
  ["safety", "Safety tests", "target"], ["models", "Models & data", "database"]];

export function GovernanceView({ initialTab = "overview" }: { initialTab?: string }) {
  const { t, project, tick } = useApp();
  const [tab, setTab] = useState<TabKey>(TABS.some(([k]) => k === initialTab) ? (initialTab as TabKey) : "overview");
  const [auditAgent, setAuditAgent] = useState("");
  const [d, err, reload] = useLoad(() => loadGov(project?.id ?? ""), [project?.id, tick]);
  const go = (k: TabKey) => { setTab(k); history.replaceState(null, "", `/governance/?tab=${k}`); };
  if (err) return <ErrorCard err={err} retry={reload} />;
  return (
    <>
      <PageTitle title={t("AI governance")}
        sub={t("Logs and controls for every AI result in this project: what ran, on what, how it ended, who decided, and the safeguards that applied.")} />
      <LineTabs label={t("Governance sections")} idPrefix="gtab" cur={tab} onPick={(k) => go(k as TabKey)} tabs={TABS.map(([key, label, icon]) => ({ key, label: t(label), icon }))} />
      <div role="tabpanel" id={`gtabpanel-${tab}`} aria-labelledby={`gtab-${tab}`} className="x-tabpanel"><DetailScope>
      {!d ? <Skeleton rows={2} height={160} /> : tab === "overview" ? <Overview d={d} go={go} onRetry={reload} />
        : tab === "assistants" ? <Assistants runs={d.runs.items} onHistory={(code) => { setAuditAgent(code); go("audit"); }} />
        : tab === "audit" ? <Audit agent={auditAgent} setAgent={setAuditAgent} />
        : tab === "safety" ? <Safety docs={d.docs} />
        : <Models d={d} />}</DetailScope></div>
    </>);
}

export function GovernanceLink({ tab, children }: { tab: TabKey; children: ReactNode }) {
  return <Link href={`/governance/?tab=${tab}`}>{children}</Link>;
}
