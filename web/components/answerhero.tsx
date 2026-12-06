"use client";
/** F-01: the answer-first hero. One sentence per open package: "Can SWG-01 be awarded today? Yes, Vendor C, INR 4.00 Cr."
 *  or "Not yet. <reason>". Data: GET /api/v1/packages/{id}/answer, which answers 404 until a package has a comparison
 *  (each failed request is settled, not thrown); with no answers this renders nothing and the home page shows its dashboard.
 *  It never awards anything itself: the buttons open the package page, where the award needs a person to confirm. */
import Link from "next/link";
import { useApp } from "@/lib/app";
import { PackageAnswer, Readiness } from "@/lib/types";
import { Icon, IconName } from "./icons";
import { Badge, toneOf } from "./x";
import { api, inr } from "@/lib/api";
import { SupplierAvatar } from "./packages/pkg-ui";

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

/** The answers are loaded together with the rest of the home page, so the hero is in place at first paint (no layout shift).
 *  Each answer reads like an assistant reply: the question, a bold verdict, the reason, then the facts and the next step. */
export function AnswerHero({ answers }: { answers: PackageAnswer[] }) {
  const { t } = useApp();
  if (!answers.length) return null;
  return (
    <section className="x-card ah-card" aria-labelledby="answer-hero-title" id="answer-hero">
      <header className="ah-head"><span className="ah-av" aria-hidden="true"><Icon name="sparkles" size={16} /></span>
        <h2 id="answer-hero-title">{t("Can it be awarded today?")}</h2><span className="x-count">{answers.length}</span><span className="grow" />
        <Link className="ah-all" href="/packages/?stage=ready">{t("All packages ready to award")}<Icon name="arrowRight" size={13} /></Link></header>
      <ul className="ah-list">{answers.map((a) => <AnswerLine key={a.package_id} a={a} />)}</ul>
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

/** "Not yet. Ask Vendor A …" -> verdict "Not yet." and the reason after it. */
function splitAnswer(text: string): [string, string] {
  const m = /^(.+?[.!?])\s+(.*)$/s.exec(text.trim());
  return m ? [m[1], m[2]] : [text, ""];
}

function AnswerLine({ a }: { a: PackageAnswer }) {
  const { t } = useApp();
  const href = `/package/?id=${a.package_id}`;
  const ok = a.can_award;
  const [verdict, reason] = splitAnswer(a.answer_text);
  const conds = ok ? (a.conditions || []) : [];
  return (
    <li className={`ah-line ah-chat ${ok ? "ok" : "warn"}`}>
      <p className="answer-q ah-q">{t("Can {code} be awarded today?").replace("{code}", a.package_code)}</p>
      <div className="ah-reply">
        <span className="ah-bot" aria-hidden="true"><Icon name="sparkles" size={14} /></span>
        <div className="ah-body">
          <p className="ah-verdict"><Icon name={ok ? "checkCircle" : "alert"} size={16} /><strong>{verdict}</strong></p>
          {reason && <p className="ah-reason">{reason}</p>}
          {conds.length > 0 && <ul className="ah-conds">{conds.map((c) => <li key={c}>{c}</li>)}</ul>}
          <div className="ah-foot">
            {a.vendor && <span className="ah-lead"><SupplierAvatar name={a.vendor} />{t("Leading bid")}: <b>{a.vendor}</b>{a.leveled_total != null && <> · <b>{inr(a.leveled_total)}</b></>}</span>}
            <span className="grow" />
            {a.primary_action === "award" ? <>
              <Link className="btn sm ghost" href={href}>{t("See proof")}</Link>
              <Link className="btn sm" href={`${href}#confirm-award`}>{t("Award")}</Link></>
              : <Link className="btn sm" href={`${href}#questions`}>{t("Send clarification")}<Icon name="arrowRight" size={13} /></Link>}
          </div>
        </div>
      </div>
    </li>
  );
}
