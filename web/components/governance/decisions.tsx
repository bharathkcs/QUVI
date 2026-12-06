"use client";
/** Decisions & approvals: everything the AI recommended that a person has to confirm. Award and deviation decisions
 *  waiting for an approver, and results an assistant handed to a person instead of finishing alone. One paged table;
 *  a row opens inline with the recommendation in full. Once someone confirms, it leaves this list. */
import Link from "next/link";
import { useApp } from "@/lib/app";
import { assistantName, humanize, plain, subjectLabel } from "@/lib/humanize";
import type { PendingDecision, RunRow } from "@/lib/models";
import { Icon } from "../icons";
import { Column, DataTable, Hi } from "../table";
import { Empty } from "../ui";
import { Badge } from "../x";
import { GovData } from "./data";

interface Row { id: string; when: string; from: string; about: string; rec: string; kind: "decision" | "review"; who: string }

const fromDecision = (d: PendingDecision & { created_at?: string }): Row => ({
  id: `d-${d.id}`, when: d.created_at || "", from: d.type === "award" ? "Award decision" : humanize(d.type), about: d.subject.package_code || "",
  rec: d.subject.recommended ? `Recommends ${d.subject.recommended}${d.subject.summary ? `. ${d.subject.summary}` : ""}` : d.subject.summary || "",
  kind: "decision", who: "An approver or the project owner",
});

const fromRun = (r: RunRow): Row => ({
  id: `r-${r.id}`, when: r.started_at, from: assistantName(r.agent), about: subjectLabel(r.subject), rec: plain(r.summary),
  kind: "review", who: "Anyone on the project can review it",
});

export function decisionRows(d: GovData): Row[] {
  return [...d.dec.map(fromDecision), ...(d.runs.items || []).filter((r) => r.status === "needs_human").map(fromRun)];
}

export function Decisions({ d }: { d: GovData }) {
  const { t } = useApp();
  const rows = decisionRows(d);
  const cols: Column<Row>[] = [
    { key: "when", header: t("When"), sort: (r) => r.when, cell: (r) => <span className="nowrap mono small">{r.when ? r.when.replace("T", " ").slice(0, 16) : t("Not recorded")}</span> },
    { key: "from", header: t("From"), sort: (r) => r.from, filter: (r) => t(r.from), cell: (r, q) => <span className="strong nowrap"><Hi text={t(r.from)} q={q} /></span> },
    { key: "about", header: t("About"), sort: (r) => r.about, cell: (r, q) => <Hi text={r.about} q={q} /> },
    { key: "rec", header: t("AI recommendation"), cell: (r, q) => <span className="clamp2"><Hi text={r.rec} q={q} /></span> },
    { key: "st", header: t("Status"), sort: (r) => r.kind, filter: (r) => t(r.kind === "decision" ? "Waiting for approval" : "Handed to a person"),
      cell: (r) => <Badge tone="attn">{t(r.kind === "decision" ? "Waiting for approval" : "Handed to a person")}</Badge> },
  ];
  return (
    <div className="x-card">
      <DataTable rows={rows} columns={cols} rowKey={(r) => r.id} searchText={(r) => `${t(r.from)} ${r.about} ${r.rec}`} searchPlaceholder={t("Search decisions")}
        initialSort={{ key: "when", dir: "desc" }} noun="decisions" exportName="ai-decisions"
        expand={(r) => (
          <dl className="gv-kv">
            <dt>{t("AI recommendation")}</dt><dd>{r.rec || t("No summary recorded")}</dd>
            <dt>{t("Who confirms")}</dt><dd>{t(r.who)}</dd>
            <dt>{t("After confirming")}</dt><dd>{t("It leaves this list. The decision is stored with who confirmed it and why.")}</dd>
            {r.kind === "decision" && <><dt>{t("Where")}</dt><dd><Link href="/packages/"><Icon name="package" size={13} /> {t("Go to Packages & bids to decide")}</Link></dd></>}
          </dl>)}
        empty={<Empty icon="checkCircle" tone="ok" title={t("Nothing is waiting for a person.")} hint={t("AI recommendations that need someone to confirm them appear here.")} />} />
    </div>);
}
