"use client";
/** F-01: the answer-first hero. One sentence per open package: "Can SWG-01 be awarded today? Yes, Vendor C, INR 4.00 Cr."
 *  or "Not yet. <reason>". Data: GET /api/v1/packages/{id}/answer, which answers 404 until a package has a comparison
 *  (each failed request is settled, not thrown); with no answers this renders nothing and the home page shows its dashboard.
 *  It never awards anything itself: the buttons open the package page, where the award needs a person to confirm. */
import Link from "next/link";
import { api } from "@/lib/api";
import { useApp } from "@/lib/app";
import { PackageAnswer, Readiness } from "@/lib/types";
import { Icon, IconName } from "./icons";
import { Badge, toneOf } from "./x";

/** The fields of a package that the hero needs. */
export interface HeroPackage { id: string; code: string; status: string }

const MAX_PACKAGES = 3;
/** Only packages whose bids have been compared have an answer; asking for the others would only return 404s. */
const COMPARED = new Set(["awaiting_award"]);

/** The answers for the first few compared packages. Failed requests are settled, never thrown (an uncompared package answers 404). */
export async function loadAnswers(pkgs: HeroPackage[]): Promise<PackageAnswer[]> {
  const open = pkgs.filter((p) => COMPARED.has(p.status)).slice(0, MAX_PACKAGES);
  const got = await Promise.allSettled(open.map((p) => api<PackageAnswer>(`/packages/${p.id}/answer`)));
  return got.flatMap((r, i) => (r.status === "fulfilled" && r.value ? [{ ...r.value, package_id: r.value.package_id || open[i].id }] : []));
}

/** The answers are loaded together with the rest of the home page, so the hero is in place at first paint (no layout shift). */
export function AnswerHero({ answers }: { answers: PackageAnswer[] }) {
  const { t } = useApp();
  if (!answers.length) return null;
  return (
    <section className="x-card answer-hero" aria-labelledby="answer-hero-title" id="answer-hero">
      <header className="x-card-h"><h2 id="answer-hero-title">{t("Can it be awarded today?")}</h2><span className="x-count">{answers.length}</span></header>
      <ul className="answer-list">{answers.map((a) => <AnswerLine key={a.package_id} a={a} />)}</ul>
      <footer className="x-card-f"><Link href="/packages/?stage=ready">{t("View all packages ready to award")}<Icon name="arrowRight" size={14} /></Link></footer>
    </section>
  );
}

/** Award readiness as icon + label + tone, so it never depends on colour alone. */
export const READINESS: Record<Readiness, { label: string; icon: IconName; tone: string }> = {
  READY: { label: "Ready to award", icon: "checkCircle", tone: "ok" },
  READY_WITH_CONDITIONS: { label: "Ready, with conditions", icon: "info", tone: "warn" },
  NOT_READY: { label: "Not ready", icon: "xCircle", tone: "bad" },
};

export function ReadinessChip({ status }: { status: Readiness }) {
  const { t } = useApp();
  const r = READINESS[status] || READINESS.NOT_READY;
  return <Badge tone={toneOf(r.tone)}>{t(r.label)}</Badge>;
}

function AnswerLine({ a }: { a: PackageAnswer }) {
  const { t } = useApp();
  const href = `/package/?id=${a.package_id}`;
  const conds = a.conditions || [];
  const facts = [
    a.comparable_vendors != null ? `${a.comparable_vendors} ${t(a.comparable_vendors === 1 ? "comparable bid" : "comparable bids")}` : null,
    conds.length ? `${conds.length} ${t(conds.length === 1 ? "condition" : "conditions")}` : null,
    a.clarifications ? `${a.clarifications} ${t(a.clarifications === 1 ? "question to send" : "questions to send")}` : null,
  ].filter(Boolean).join(", ");
  const ok = a.can_award;
  return (
    <li className={`answer-line ${ok ? "ok" : "warn"}`}>
      <span className={`hc ${ok ? "ok" : "warn"}`}><Icon name={ok ? "check" : "alert"} size={15} /></span>
      <div className="grow">
        <p className="answer-q">{t("Can {code} be awarded today?").replace("{code}", a.package_code)}{" "}
          <strong className={ok ? "tone-ok" : "warn-text"}>{a.answer_text}</strong></p>
        <p className="rm row u-gap-8"><ReadinessChip status={a.award_readiness} />
          {a.decided_by === "rules" && <span className="small muted"><Icon name="shield" size={12} /> {t("Checked against your rules and documents")}</span>}
          {facts && <span className="small muted">{facts}</span>}</p>
        {ok && conds.length > 0 && <ul className="small answer-conds">{conds.map((c) => <li key={c}>{c}</li>)}</ul>}
      </div>
      <div className="row">
        {a.primary_action === "award" ? <>
          <Link className="btn sm ghost" href={href}>{t("See proof")}</Link>
          <Link className="btn sm" href={`${href}#confirm-award`}>{t("Award")}</Link></>
          : <Link className="btn sm" href={`${href}#questions`}>{t("Send clarification")}</Link>}
      </div>
    </li>
  );
}
