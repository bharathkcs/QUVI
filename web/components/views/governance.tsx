"use client";
/** AI governance, kept to what each role needs: Overview (the week in plain words), Decisions & approvals (what the AI
 *  recommended that a person must confirm), Activity log (every AI result). Approvers and owners also get Controls
 *  (safeguards, assistants, models, safety tests); everyone else sees the controls folded under Overview.
 *  Each tab lives in components/governance/. */
import Link from "next/link";
import { ReactNode, useState } from "react";
import { api } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import type { IconName } from "../icons";
import { ErrorCard, Skeleton } from "../ui";
import { DetailScope, LineTabs, PageTitle } from "../x";
import { Audit } from "../governance/audit";
import { Controls } from "../governance/controls";
import { LEAD_ROLES, loadGov, OLD_TAB, ProjectRole, TabKey } from "../governance/data";
import { decisionRows, Decisions } from "../governance/decisions";
import { Overview } from "../governance/overview";

const TABS: [TabKey, string, IconName][] = [["overview", "Overview", "shield"], ["decisions", "Decisions & approvals", "users"],
  ["activity", "Activity log", "history"], ["controls", "Controls", "sliders"]];

/** The signed-in person's role on this project (owner, approver or viewer); null while unknown or unavailable. */
function useProjectRole(): ProjectRole | null {
  const { me, project } = useApp();
  const pid = project?.id ?? "";
  const [members] = useLoad(() => (pid ? api<{ user_id: string; role: ProjectRole }[]>(`/projects/${pid}/members`).catch(() => []) : Promise.resolve([])), [pid]);
  return members?.find((m) => m.user_id === me?.id)?.role ?? null;
}

/** `admin`: shown inside the admin console, where every tab is visible and the page address is left alone. */
export function GovernanceView({ initialTab = "overview", admin = false }: { initialTab?: string; admin?: boolean }) {
  const { t, project, tick } = useApp();
  const role = useProjectRole();
  const lead = admin || (!!role && LEAD_ROLES.includes(role));
  const wanted = OLD_TAB[initialTab] ?? (TABS.some(([k]) => k === initialTab) ? (initialTab as TabKey) : "overview");
  const [picked, setTab] = useState<TabKey>(wanted);
  const tab: TabKey = picked === "controls" && !lead ? "overview" : picked;
  const [auditAgent, setAuditAgent] = useState("");
  const [d, err, reload] = useLoad(() => loadGov(project?.id ?? ""), [project?.id, tick]);
  const go = (k: TabKey) => { setTab(k); if (!admin) history.replaceState(null, "", `/governance/?tab=${k}`); };
  if (err) return <ErrorCard err={err} retry={reload} />;
  const waiting = d ? decisionRows(d).length : undefined;
  const tabs = TABS.filter(([k]) => k !== "controls" || lead)
    .map(([key, label, icon]) => ({ key, label: t(label), icon, ...(key === "decisions" ? { count: waiting, alert: !!waiting } : {}) }));
  return (
    <>
      {!admin && <PageTitle title={t("AI governance")} sub={t("What the AI did, what is waiting for a person, and a full record of every AI result in this project.")} />}
      <LineTabs label={t("Governance sections")} idPrefix="gtab" cur={tab} onPick={(k) => go(k as TabKey)} tabs={tabs} />
      <div role="tabpanel" id={`gtabpanel-${tab}`} aria-labelledby={`gtab-${tab}`} className="x-tabpanel"><DetailScope>
      {!d ? <Skeleton rows={2} height={160} /> : tab === "overview" ? <Overview d={d} go={go} onRetry={reload} showControls={lead} />
        : tab === "decisions" ? <Decisions d={d} />
        : tab === "activity" ? <Audit agent={auditAgent} setAgent={setAuditAgent} />
        : <Controls d={d} go={go} onHistory={(code) => { setAuditAgent(code); go("activity"); }} />}</DetailScope></div>
    </>);
}

export function GovernanceLink({ tab, children }: { tab: TabKey; children: ReactNode }) {
  return <Link href={`/governance/?tab=${tab}`}>{children}</Link>;
}
