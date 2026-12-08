"use client";
/** "Who it's for": the people who use QUVI, each with the pains of their day today and what changes with QUVI.
 *  Plays role by role once on screen; pauses on hover or focus; any role can be picked. */
import { CSSProperties } from "react";
import { useApp } from "@/lib/app";
import { Icon, IconName } from "./icons";
import { BrandLogo } from "./x";
import { useAutoCycle } from "./landing-motion";

const ROLE_MS = 7000;
const v = (o: Record<string, string | number>) => o as CSSProperties;

interface Role { role: string; icon: IconName; hue: string; line: string; pains: string[]; fixes: string[] }
const ROLES: Role[] = [
  { role: "Procurement manager", icon: "scale", hue: "iris", line: "Has to defend every award in the meeting.",
    pains: ["Levels long bids by hand in spreadsheets", "Freight, taxes and exclusions hide in the fine print", "Chases suppliers through long email threads"],
    fixes: ["Every bid read and put on the same footing", "Hidden extras added back, with the page they came from", "Clarification emails drafted in one click, ready for Gmail"] },
  { role: "Project manager", icon: "target", hue: "teal", line: "Owns the date the site needs the equipment.",
    pains: ["Finds out about late equipment on delivery day", "Cannot see which item will hold up the site first", "Books cranes and crews against hopeful dates"],
    fixes: ["Every item checked against the site date", "A late-first list, so the right item gets attention", "Realistic arrival ranges instead of one promised date"] },
  { role: "Engineer", icon: "checkCircle", hue: "violet", line: "Signs off that what arrives matches the spec.",
    pains: ["Compares datasheets with the spec by eye", "Mismatches show up after the equipment is built", "No quick way to find an equivalent when something fails"],
    fixes: ["Datasheet against spec, clause by clause", "Mismatches flagged before the order is placed", "Equivalent alternatives, with the trade-offs spelled out"] },
  { role: "Leadership & finance", icon: "award", hue: "amber", line: "Approves the money and carries the risk.",
    pains: ["Gets a recommendation without the reasons", "Cannot trace a number back to the document", "Vendor background checks are patchy"],
    fixes: ["One clear answer with the reasons, in plain words", "Every number linked to its source page", "Vendors checked against registries and watch lists"] },
];

export function Personas() {
  const { t } = useApp();
  const { ref, on, setOn, running, holdProps } = useAutoCycle<HTMLDivElement>(ROLES.length, ROLE_MS);
  const r = ROLES[on];
  return (
    <section className="lp-sec" id="who"><div className="lp-in">
      <div className="lp-head">
        <p className="lp-kicker hue-amber">{t("Who it's for")}</p>
        <h2 className="lp-h">{t("Built for the people who carry the risk of an award")}</h2>
        <p className="lp-sub">{t("Pick a role to see what their day looks like today, and what changes with QUVI.")}</p>
      </div>
      <div className="ps" ref={ref} {...holdProps}>
        <div className="ps-roles" role="tablist" aria-label={t("Roles")}>{ROLES.map((x, i) => (
          <button key={x.role} type="button" role="tab" aria-selected={on === i} className={`ps-role hue-${x.hue} ${on === i ? "on" : ""}`} onClick={() => setOn(i)}>
            <span className="ps-role-ic"><Icon name={x.icon} size={16} /></span><span>{t(x.role)}</span>
            <span className="ps-prog" aria-hidden="true">{on === i && running && <span key={on} style={{ animationDuration: `${ROLE_MS}ms` }} />}</span>
          </button>))}</div>
        <div className={`ps-stage hue-${r.hue}`} role="tabpanel" key={on}>
          <p className="ps-line"><span className="ps-line-ic"><Icon name={r.icon} size={18} /></span><span><b>{t(r.role)}</b> · {t(r.line)}</span></p>
          <div className="ps-grid">
            <div className="ps-card pain"><p className="ps-card-h"><Icon name="alert" size={15} />{t("Their day today")}</p>
              <ul>{r.pains.map((p, k) => <li key={p} style={v({ "--k": k })}><span className="ps-x"><Icon name="xCircle" size={15} /></span>{t(p)}</li>)}</ul></div>
            <div className="ps-mid" aria-hidden="true"><span className="ps-flow"><i /><i /><i /></span><span className="ps-core"><BrandLogo kind="icon" /></span><span className="ps-flow"><i /><i /><i /></span></div>
            <div className="ps-card fix"><p className="ps-card-h"><Icon name="sparkles" size={15} />{t("With QUVI")}</p>
              <ul>{r.fixes.map((p, k) => <li key={p} style={v({ "--k": k })}><span className="ps-ok"><Icon name="checkCircle" size={15} /></span>{t(p)}</li>)}</ul></div>
          </div>
        </div>
      </div>
    </div></section>);
}
