"use client";
/** Step 3: a new project's checklist. Create package -> Add bids (3 ways) -> Open -> Answer gaps -> Award, each linked to the
 *  exact screen. Shown on your own projects until a package is awarded. */
import Link from "next/link";
import { useApp } from "@/lib/app";
import type { PackageRow } from "@/lib/models";
import { Icon } from "../icons";

const AFTER: Record<string, number> = { draft: 1, open: 2, closed: 3, awaiting_award: 4, awarded: 5 };

/** Steps done so far, from the furthest package's status (draft = created, open = inviting bids, closed = opened…). */
function stage(pks: PackageRow[]): number {
  return pks.length ? Math.max(...pks.map((p) => AFTER[p.status] ?? 1)) : 0;
}

export function FirstSteps({ pks }: { pks: PackageRow[] }) {
  const { t, project } = useApp();
  if (!project || project.is_demo) return null;
  const at = stage(pks);
  if (at >= 5) return null;
  const pkg = pks[0] ? `/package/?id=${pks[0].id}` : "/packages/";
  const steps: [string, string, string][] = [
    ["Create a package", "One package per thing you buy (for example a transformer).", "/packages/"],
    ["Add bids", "Three ways: add a bid you received, send suppliers a bid link, or let your mailbox file emails with the package reference.", pkg],
    ["Open the bids and compare", "QUVI checks each supplier and lines the bids up on the same scope.", pkg],
    ["Answer the gaps", "Send the drafted questions to suppliers; their replies update the comparison.", pkg],
    ["Award", "You choose the supplier; your name and reason are recorded.", pkg],
  ];
  return (
    <section className="x-card first-steps" aria-label={t("Get started")}>
      <header className="x-card-h"><h2>{t("Get started")}</h2><span className="x-count">{at} / {steps.length}</span></header>
      <ol className="fs-list">{steps.map(([title, hint, href], i) => (
        <li key={title} className={i < at ? "done" : i === at ? "now" : ""}>
          <span className="fs-dot" aria-hidden="true">{i < at ? <Icon name="check" size={12} /> : i + 1}</span>
          <span className="grow"><Link href={href}><b>{t(title)}</b></Link><span className="small muted">{t(hint)}</span></span>
          {i < at && <span className="sr-only">{t("done")}</span>}
        </li>))}</ol>
    </section>);
}
