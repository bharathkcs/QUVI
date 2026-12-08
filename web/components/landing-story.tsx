"use client";
/** Landing "story": three short animated scenes of what goes wrong in procurement today (the pile of documents, the
 *  cheapest bid that was not, the delivery that lands after the site needed it), then the fix: QUVI turns the pile into
 *  one checked answer. Plays by itself once seen, pauses on hover or focus, any chapter can be picked. Pure CSS
 *  motion; under reduced motion every scene shows its final frame. */
import { CSSProperties, useEffect, useRef, useState } from "react";
import { useApp } from "@/lib/app";
import { Icon, IconName } from "./icons";
import { BrandLogo } from "./x";

const CHAPTER_MS = 6500;
const v = (o: Record<string, string | number>) => o as CSSProperties;

interface Chapter { kind: "pain" | "fix"; title: string; text: string; cost: string; icon: IconName }
const CHAPTERS: Chapter[] = [
  { kind: "pain", icon: "mail", title: "Forty documents, one deadline",
    text: "Bids arrive as scans, spreadsheets and long email threads. Someone reads every page by hand before the award meeting.",
    cost: "Days of reading for every package" },
  { kind: "pain", icon: "wallet", title: "The cheapest bid was not the cheapest",
    text: "One supplier left freight out of the price. Found after the award, the saving turns into an overrun.",
    cost: "Hidden extras found too late" },
  { kind: "pain", icon: "truck", title: "The equipment lands after the site needs it",
    text: "A promised date slips past the day the site needs the panel. Crews and cranes wait, and nobody saw it coming.",
    cost: "Delays discovered on delivery day" },
  { kind: "fix", icon: "checkCircle", title: "With QUVI: one clear answer, before you sign",
    text: "QUVI reads every document, puts the bids on the same footing, checks delivery against the site schedule and links every number to its page. A person still approves the award.",
    cost: "Checked, explained and ready to decide" },
];

const MAILS = ["Re: Re: Fwd: revised quote v3", "Datasheet (scanned).pdf", "BOQ_final_FINAL.xlsx", "Freight clarification?", "Revised delivery date", "Payment terms attached"];
const FILES: [string, string][] = [["PDF", "rose"], ["XLSX", "teal"], ["DOC", "sky"], ["PDF", "rose"], ["ZIP", "amber"], ["PDF", "rose"]];

function ScenePile() {
  const { t } = useApp();
  return (<div className="st-scene st-pile">
    <div className="st-mailbox"><div className="st-mail-head"><Icon name="mail" size={15} /><b>{t("Inbox")} · RFQ-TRF-01</b><span className="st-unread">47</span></div>
      <ul>{MAILS.map((m, k) => <li key={m} style={v({ "--k": k })}><span className="st-dot" />{m}</li>)}</ul></div>
    <div className="st-heap" aria-hidden="true">{FILES.map(([f, hue], k) => (
      <span key={k} className={`st-file hue-${hue}`} style={v({ "--k": k, "--r": `${(k % 2 ? 1 : -1) * (6 + k * 3)}deg` })}><Icon name="file" size={14} />{f}</span>))}</div>
    <p className="st-deadline"><Icon name="clock" size={14} />{t("Award meeting today, 5 pm")}</p>
  </div>);
}

function SceneHidden() {
  const { t } = useApp();
  return (<div className="st-scene st-hidden">
    <ul className="st-bids">
      <li className="st-a"><span>Vendor A</span><span className="st-track"><span /></span><b>1.92 Cr</b><span className="st-tag st-tag-a">{t("Really lowest")}</span></li>
      <li className="st-b"><span>Vendor B</span><span className="st-track"><span /></span><b className="st-price-b"><span className="st-old">1.88 Cr</span><span className="st-new">2.02 Cr</span></b>
        <span className="st-tag st-tag-b">{t("Lowest?")}</span></li>
      <li className="st-c"><span>Vendor C</span><span className="st-track"><span /></span><b>2.05 Cr</b></li>
    </ul>
    <span className="st-lens" aria-hidden="true"><Icon name="search" size={22} /></span>
    <p className="st-catch"><Icon name="alert" size={15} />{t("Freight not included: + INR 14 lakh")}</p>
  </div>);
}

function SceneLate() {
  const { t } = useApp();
  return (<div className="st-scene st-late">
    <div className="st-road"><span className="st-road-ok" /><span className="st-road-late" />
      <span className="st-flag"><Icon name="flag" size={14} /><span>{t("Needed on site")}<br /><b>12 Mar</b></span></span>
      <span className="st-truck"><Icon name="truck" size={22} /></span></div>
    <div className="st-months" aria-hidden="true"><span>Jan</span><span>Feb</span><span>Mar</span><span>Apr</span></div>
    <p className="st-alarm"><Icon name="siren" size={15} /><span><b>{t("23 days late")}</b>: {t("crane booked, crew waiting")}</span></p>
  </div>);
}

function SceneFix() {
  const { t } = useApp();
  const ticks = ["Freight added to Vendor B: no longer lowest", "Vendor C misses the site date", "Every number linked to its page"];
  return (<div className="st-scene st-fix">
    <div className="st-in" aria-hidden="true">{(["file", "mail", "calendar", "scan"] as IconName[]).map((ic, k) => <span key={ic} style={v({ "--k": k })}><Icon name={ic} size={15} /></span>)}</div>
    <span className="st-core"><BrandLogo kind="icon" /></span>
    <div className="st-answer"><p className="st-answer-h"><Icon name="award" size={15} />{t("Can we award today?")}</p>
      <p className="st-answer-a"><b>{t("Yes, Vendor A")}</b> · INR 1.92 Cr</p>
      <ul>{ticks.map((x, k) => <li key={x} style={v({ "--k": k })}><Icon name="checkCircle" size={14} />{t(x)}</li>)}</ul>
      <span className="st-stamp"><Icon name="users" size={13} />{t("Waiting for your approval")}</span></div>
  </div>);
}

const SCENES = [ScenePile, SceneHidden, SceneLate, SceneFix];

export function Story() {
  const { t } = useApp();
  const [on, setOn] = useState(0);
  const [hold, setHold] = useState(false);
  const [seen, setSeen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === "undefined") { setSeen(true); return; }
    const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { setSeen(true); io.disconnect(); } }, { threshold: 0.3 });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  useEffect(() => {
    if (!seen || hold) return;
    const id = setTimeout(() => setOn((i) => (i + 1) % CHAPTERS.length), CHAPTER_MS);
    return () => clearTimeout(id);
  }, [seen, hold, on]);
  const c = CHAPTERS[on];
  const Scene = SCENES[on];
  const holdOn = { onPointerEnter: () => setHold(true), onPointerLeave: () => setHold(false), onFocus: () => setHold(true), onBlur: () => setHold(false) };
  return (
    <section className="lp-sec" id="story"><div className="lp-in">
      <div className="lp-head">
        <p className="lp-kicker hue-rose">{t("Why QUVI")}</p>
        <h2 className="lp-h">{t("Procurement goes wrong in the same three places")}</h2>
        <p className="lp-sub">{t("A short story of an ordinary award, first without QUVI, then with it.")}</p>
      </div>
      <div className="st-wrap" ref={ref} {...holdOn}>
        <div className="st-chapters" role="tablist" aria-label={t("Story chapters")}>{CHAPTERS.map((ch, i) => (
          <button key={ch.title} type="button" role="tab" aria-selected={on === i} className={`st-chap ${ch.kind} ${on === i ? "on" : ""} ${i < on ? "done" : ""}`} onClick={() => setOn(i)}>
            <span className="st-bar"><span style={on === i && seen && !hold ? { animationDuration: `${CHAPTER_MS}ms` } : undefined} className={on === i && seen && !hold ? "run" : ""} /></span>
            <span className="st-chap-l"><Icon name={ch.icon} size={14} />{ch.kind === "fix" ? t("The fix") : `${t("Problem")} ${i + 1}`}</span></button>))}</div>
        <div className={`st-stage ${c.kind}`} role="tabpanel">
          <div className="st-copy" key={`c${on}`}>
            <p className={`st-kind ${c.kind}`}>{c.kind === "fix" ? t("The fix") : `${t("Problem")} ${on + 1} ${t("of")} 3`}</p>
            <h3>{t(c.title)}</h3>
            <p>{t(c.text)}</p>
            <p className={`st-cost ${c.kind}`}><Icon name={c.kind === "fix" ? "checkCircle" : "alert"} size={15} />{t(c.cost)}</p>
          </div>
          <div className="st-view" key={`s${on}`} aria-hidden="true"><Scene /></div>
        </div>
      </div>
    </div></section>);
}
