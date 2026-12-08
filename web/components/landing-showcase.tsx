"use client";
/** Hero showcase: a light app window that slides by itself through four things QUVI does (compare & award, the
 *  equipment tracker, Ask, supplier questions). Drawn in code, not screenshots. Pauses on hover or focus; any view can
 *  be picked from the tabs underneath. Scene animations restart each time a view comes in. */
import { CSSProperties } from "react";
import { useApp } from "@/lib/app";
import { Icon, IconName } from "./icons";
import { BrandLogo } from "./x";
import { useAutoCycle } from "./landing-motion";

const SLIDE_MS = 5200;
const v = (o: Record<string, string | number>) => o as CSSProperties;

interface Slide { label: string; icon: IconName; hue: string }
const SLIDES: Slide[] = [
  { label: "Compare bids", icon: "scale", hue: "iris" },
  { label: "Track delivery", icon: "truck", hue: "teal" },
  { label: "Ask QUVI", icon: "ask", hue: "violet" },
  { label: "Supplier emails", icon: "mail", hue: "amber" },
];

const BIDS = [
  { name: "Vendor A", price: "1.92 Cr", days: "112 d", w: 78, tone: "ok", check: "All clear", icon: "checkCircle" as IconName, best: true },
  { name: "Vendor B", price: "2.02 Cr", days: "168 d", w: 92, tone: "warn", check: "Freight added", icon: "alert" as IconName, best: false },
  { name: "Vendor C", price: "2.05 Cr", days: "98 d", w: 100, tone: "bad", check: "Spec mismatch", icon: "xCircle" as IconName, best: false },
];

function ViewCompare() {
  const { t } = useApp();
  return (<div className="sv sv-compare">
    <div className="sv-head"><b>{t("MV panels")} · 3 {t("bids")}</b><span className="sv-pill ok"><Icon name="award" size={12} />{t("Recommended")}: Vendor A</span></div>
    <div className="sv-table">
      <div className="sv-tr sv-th"><span>{t("Supplier")}</span><span>{t("Landed price")}</span><span>{t("Delivery")}</span><span>{t("Checks")}</span></div>
      {BIDS.map((b, k) => (
        <div key={b.name} className={`sv-tr tone-${b.tone} ${b.best ? "best" : ""}`} style={v({ "--k": k, "--w": `${b.w}%` })}>
          <span className="sv-sup"><i>{b.name.slice(-1)}</i>{b.name}</span>
          <span className="sv-price"><span className="sv-bar"><span /></span><b>{b.price}</b></span>
          <span>{b.days}</span>
          <span className={`sv-chk ${b.tone}`}><Icon name={b.icon} size={12} />{t(b.check)}</span>
        </div>))}
    </div>
    <div className="sv-foot"><span className="sv-btn"><Icon name="award" size={13} />{t("Award to Vendor A")}</span><span className="sv-note"><Icon name="users" size={13} />{t("Needs your approval")}</span></div>
  </div>);
}

const ITEMS = [
  { name: "Transformer 2.5 MVA", state: "On track", tone: "ok", p: 82 },
  { name: "MV panel · 11 kV", state: "At risk · 9 days", tone: "warn", p: 54 },
  { name: "Chiller 400 TR", state: "Late · 23 days", tone: "bad", p: 31 },
  { name: "DG set 1250 kVA", state: "On track", tone: "ok", p: 68 },
];

function ViewTrack() {
  const { t } = useApp();
  return (<div className="sv sv-track">
    <div className="sv-head"><b>{t("Equipment tracker")}</b><span className="sv-mix" aria-hidden="true"><i className="ok" /><i className="warn" /><i className="bad" /></span></div>
    <ul>{ITEMS.map((it, k) => (
      <li key={it.name} className={`tone-${it.tone}`} style={v({ "--k": k, "--p": `${it.p}%` })}>
        <span className="sv-it"><Icon name="box" size={14} />{it.name}</span>
        <span className="sv-route"><span className="sv-line" /><span className="sv-truck"><Icon name="truck" size={13} /></span><span className="sv-site"><Icon name="flag" size={11} /></span></span>
        <span className={`sv-chk ${it.tone}`}>{t(it.state)}</span>
      </li>))}</ul>
    <p className="sv-alert"><Icon name="siren" size={14} />{t("Chiller lands after the site date: plan B suggested")}</p>
  </div>);
}

function ViewAsk() {
  const { t } = useApp();
  const steps = ["Reading 3 bids", "Checking site dates", "Checking the vendors"];
  return (<div className="sv sv-ask">
    <p className="sv-q">{t("Which bid can we award today?")}</p>
    <ul className="sv-think">{steps.map((s, k) => <li key={s} style={v({ "--k": k })}><Icon name="checkCircle" size={13} />{t(s)}</li>)}</ul>
    <div className="sv-a"><span className="sv-a-ic"><BrandLogo kind="icon" /></span>
      <div><p><b>{t("Vendor A, for INR 1.92 Cr.")}</b> {t("Vendor B left freight out (+14 lakh) and Vendor C misses the 12 Mar site date.")}</p>
        <p className="sv-src"><span><Icon name="link" size={11} />Bid A · p.12</span><span><Icon name="link" size={11} />{t("Schedule")} · r.41</span></p></div></div>
    <p className="sv-input"><span>{t("Ask a follow-up, in English, Tamil or Hindi")}</span><i><Icon name="send" size={13} /></i></p>
  </div>);
}

function ViewMail() {
  const { t } = useApp();
  const qs = ["Is freight to site included in your price?", "Can you deliver to site by 12 March?", "Please confirm the payment terms."];
  return (<div className="sv sv-mail">
    <div className="sv-mhead"><span><b>{t("To")}</b> Vendor B {t("team")}</span><span><b>{t("Subject")}</b> RFQ-TRF-01 · 3 {t("questions on your bid")}</span></div>
    <div className="sv-mbody">
      <p style={v({ "--k": 0 })}>{t("Hi Vendor B team, good day.")}</p>
      <p style={v({ "--k": 1 })}>{t("Thank you for your bid. Before we compare it, could you confirm:")}</p>
      <ol>{qs.map((q, k) => <li key={q} style={v({ "--k": k + 2 })}>{k + 1}. {t(q)}</li>)}</ol>
    </div>
    <div className="sv-foot"><span className="sv-btn"><Icon name="send" size={13} />{t("Open in Gmail")}</span><span className="sv-ghost"><Icon name="copy" size={13} />{t("Copy")}</span></div>
  </div>);
}

const VIEWS = [ViewCompare, ViewTrack, ViewAsk, ViewMail];

export function Showcase() {
  const { t } = useApp();
  const { ref, on, setOn, running, holdProps } = useAutoCycle<HTMLDivElement>(SLIDES.length, SLIDE_MS);
  return (
    <div className="sw-wrap" ref={ref} {...holdProps}>
      <span className="sw-float f1" aria-hidden="true"><Icon name="alert" size={14} />{t("Freight found: +14 lakh")}</span>
      <span className="sw-float f3" aria-hidden="true"><Icon name="checkCircle" size={14} />{t("Approved by the project lead")}</span>
      <div className="sw" role="region" aria-roledescription="carousel" aria-label={t("What QUVI looks like")}>
        <div className="sw-bar" aria-hidden="true"><span className="sw-dots"><i /><i /><i /></span>
          <span className="sw-url"><Icon name="lock" size={11} />quvi · RFQ-TRF-01 · {t("Substation package")}</span></div>
        <div className="sw-body">
          <div className="sw-side" aria-hidden="true"><span className="sw-logo"><BrandLogo kind="icon" /></span>
            {SLIDES.map((s, i) => <span key={s.label} className={`sw-nav hue-${s.hue} ${on === i ? "on" : ""}`}><Icon name={s.icon} size={15} /></span>)}</div>
          <div className="sw-view">
            <div className="sw-track" style={v({ "--i": on })}>{VIEWS.map((View, i) => (
              <div key={i} className={`sw-slide ${on === i ? "on" : ""}`} aria-hidden={on !== i}><View /></div>))}</div>
          </div>
        </div>
      </div>
      <div className="sw-tabs" role="tablist" aria-label={t("Product views")}>{SLIDES.map((s, i) => (
        <button key={s.label} type="button" role="tab" aria-selected={on === i} className={`sw-tab hue-${s.hue} ${on === i ? "on" : ""}`} onClick={() => setOn(i)}>
          <Icon name={s.icon} size={14} /><span>{t(s.label)}</span>
          <span className="sw-prog" aria-hidden="true">{on === i && running && <span key={on} style={{ animationDuration: `${SLIDE_MS}ms` }} />}</span>
        </button>))}</div>
    </div>);
}
