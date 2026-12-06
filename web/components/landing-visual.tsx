"use client";
/** Landing illustration in the hero (no product screenshots): documents flow into the QUVI hub, where the nine agents
 *  orbit and check them, and one clear answer comes out. Pure CSS motion; still under reduced motion.
 *  Hovering the hub pauses the orbit; hovering an agent names it. `MiniHub` is the same orbit, smaller,
 *  for the sign-in screen. */
import { CSSProperties } from "react";
import { useApp } from "@/lib/app";
import { Icon, IconName } from "./icons";
import { BrandLogo } from "./x";

const DOCS: { name: string; kind: string; icon: IconName; hue: string }[] = [
  { name: "Bid · Vendor A.pdf", kind: "42 pages · price, scope, terms", icon: "file", hue: "iris" },
  { name: "Datasheet · MV panel.pdf", kind: "18 clauses vs. your spec", icon: "scan", hue: "teal" },
  { name: "Site schedule.xlsx", kind: "required-on-site dates", icon: "calendar", hue: "amber" },
];

const ORBIT: { icon: IconName; hue: string; label: string }[] = [
  { icon: "upload", hue: "iris", label: "Intake" }, { icon: "shield", hue: "teal", label: "Vendor trust" },
  { icon: "scale", hue: "violet", label: "Bid leveling" }, { icon: "checkCircle", hue: "rose", label: "Submittal check" },
  { icon: "clock", hue: "amber", label: "Lead time" }, { icon: "globe", hue: "sky", label: "Global watch" },
  { icon: "truck", hue: "rose", label: "Delivery risk" }, { icon: "layers", hue: "violet", label: "Alternatives" },
  { icon: "ask", hue: "teal", label: "Ask" },
];
const MINI_COUNT = 6;          // the sign-in panel's small hub shows the first six, evenly spaced

const RESULT: { icon: IconName; text: string; tone: string }[] = [
  { icon: "checkCircle", text: "Lowest true price: Vendor A", tone: "ok" },
  { icon: "alert", text: "Freight left out of Vendor B, added", tone: "warn" },
  { icon: "clock", text: "Vendor C misses the site date", tone: "bad" },
  { icon: "link", text: "Every number linked to its page", tone: "info" },
];

const vars = (v: Record<string, string | number>) => v as CSSProperties;

function Beam() {
  return <div className="lv-beam" aria-hidden="true"><span /><span /><span /></div>;
}

/** The orbit itself; `small` draws it at login-panel size without labels. */
function Orbit({ small = false }: { small?: boolean }) {
  const { t } = useApp();
  return (
    <>
      <span className="lv-ring r1" aria-hidden="true" /><span className="lv-ring r2" aria-hidden="true" /><span className="lv-pulse" aria-hidden="true" />
      <div className="lv-orbit">{(small ? ORBIT.slice(0, MINI_COUNT) : ORBIT).map((o, i) => (
        <span key={o.label} className={`lv-sat hue-${o.hue}`} style={vars({ "--i": i })}>
          <span className="lv-sat-in" role={small ? undefined : "img"} aria-label={small ? undefined : t(o.label)}><Icon name={o.icon} size={small ? 14 : 16} />
            {!small && <span className="lv-tip" aria-hidden="true">{t(o.label)}</span>}</span></span>))}</div>
      <span className="lv-core"><BrandLogo kind="icon" /></span>
    </>);
}

function Hub() {
  const { t } = useApp();
  return (
    <div className="lv-hub" role="group" aria-label={t("Nine specialist agents check every document")}><Orbit /></div>);
}

/** Decorative copy of the hub for the sign-in screen's brand panel. */
export function MiniHub() {
  return <div className="lv-hub lv-mini" aria-hidden="true"><Orbit small /></div>;
}

export function LandingVisual() {
  const { t } = useApp();
  return (
    <div className="lv-stage">
      <ul className="lv-docs" aria-label={t("Your documents")}>{DOCS.map((d, i) => (
        <li key={d.name} className={`lv-doc hue-${d.hue}`} style={{ animationDelay: `${i * -2}s` }}>
          <span className="lv-doc-ic"><Icon name={d.icon} size={16} /></span>
          <span className="u-min0"><b>{d.name}</b><small>{t(d.kind)}</small></span><span className="lv-scan" aria-hidden="true" />
        </li>))}</ul>
      <Beam />
      <Hub />
      <Beam />
      <div className="lv-result">
        <p className="lv-result-h"><Icon name="award" size={15} />{t("Can we award today?")}</p>
        <p className="lv-result-a"><b>{t("Yes, Vendor A")}</b> · INR 1.92 Cr</p>
        <ul>{RESULT.map((r, i) => <li key={r.text} className={r.tone} style={vars({ "--k": i })}><Icon name={r.icon} size={14} />{t(r.text)}</li>)}</ul>
      </div>
    </div>);
}
