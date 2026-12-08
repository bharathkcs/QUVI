"use client";
/** The public landing page shown at `/` to signed-out visitors: a light hero with the auto-sliding product showcase
 *  and a deep-indigo fact band, then one dark navy chapter (the animated pain-to-fix story and the role-by-role pains),
 *  the feature bento and interactive steps back on light, the FAQ and a dark one-line footer. Sends first-party beacons (landing_view, cta_*) for the console's Visitors funnel.
 *  Static, no network. Motion is decorative only and stops under reduced motion (OS setting or Settings > Appearance). */
import { CSSProperties, useEffect, useRef, useState } from "react";
import { beacon } from "@/lib/api";
import { useApp } from "@/lib/app";
import { AGENTS, FAQ, HERO_ROWS, STATS, STEPS } from "./landing-data";
import { Showcase } from "./landing-showcase";
import { Personas } from "./landing-personas";
import { Bento } from "./landing-bento";
import { Icon, IconName } from "./icons";
import { BrandLogo, BRAND } from "./x";
import { Story } from "./landing-story";
import { calm } from "./landing-motion";

export type AuthIntent = "signin" | "signup" | "demo";
interface Go { go: (i: AuthIntent) => void }

const STEP_MS = 3800;          // how long each step stays highlighted while the steps play by themselves
const COUNT_MS = 1400;         // counter roll-up time


/** Marks an element "armed" (hidden, ready to animate) and then "seen" once it scrolls into view. Without motion or
 *  IntersectionObserver nothing is armed, so everything is simply shown. */
function useInView<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [armed, setArmed] = useState(false);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || calm() || typeof IntersectionObserver === "undefined") return;
    setArmed(true);
    const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { setSeen(true); io.disconnect(); } }, { rootMargin: "0px 0px -8% 0px" });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  return { ref, armed, seen };
}

/** A number that rolls up from zero the first time it is seen; the final value is in the markup from the start. */
function Counter({ n }: { n: number }) {
  const ref = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el || n === 0 || calm() || typeof IntersectionObserver === "undefined") return;
    let raf = 0;
    const io = new IntersectionObserver((es) => {
      if (!es.some((e) => e.isIntersecting)) return;
      io.disconnect();
      const t0 = performance.now();
      const step = (now: number) => {
        const p = Math.min(1, (now - t0) / COUNT_MS);
        el.textContent = String(Math.round(n * (1 - (1 - p) ** 3)));
        if (p < 1) raf = requestAnimationFrame(step);
      };
      raf = requestAnimationFrame(step);
    });
    io.observe(el);
    return () => { io.disconnect(); cancelAnimationFrame(raf); };
  }, [n]);
  return <span ref={ref}>{n}</span>;
}

/** The logo on a small white chip with a soft ring. */
function Mark({ product }: { product: string }) {
  return <><span className="lp-mark"><BrandLogo kind="icon" /></span><span>{product}</span></>;
}

function Nav({ go }: Go) {
  const { t, rc } = useApp();
  const product = t(String(rc["content.product_name"] || "QUVI"));
  return (
    <header className="lp-nav"><div className="lp-in">
      <a href="#top" className="lp-brand" aria-label={product}><Mark product={product} /></a>
      <nav aria-label={t("Page sections")} className="lp-links">
        <a href="#story">{t("Why QUVI")}</a><a href="#who">{t("Who it's for")}</a><a href="#features">{t("Features")}</a>
        <a href="#how">{t("How it works")}</a><a href="#faq">FAQ</a></nav>
      <span className="grow" />
      <button className="ghost sm lp-nav-ghost" onClick={() => go("signin")}>{t("Sign in")}</button>
      <button className="sm lp-go" onClick={() => go("signup")}>{t("Create account")}</button>
    </div></header>
  );
}

const STAT_ICONS: IconName[] = ["agents", "target", "globe", "shield"];

function Stats() {
  const { t } = useApp();
  return (
    <ul className="lp-stats">{STATS.map((s, i) => (
      <li key={s.label} className={`lp-stat s${i}`}><span className="lp-stat-ic"><Icon name={STAT_ICONS[i]} size={20} /></span>
        <span className="lp-stat-tx"><b><Counter n={s.n} /></b><span>{t(s.label)}</span></span></li>))}</ul>);
}

function Hero({ go }: Go) {
  const { t } = useApp();
  const ticks = ["Every number linked to its source", "A person approves every award", "English, Tamil and Hindi"];
  return (
    <section className="lp-hero" id="top"><div className="lp-in lp-hero-grid">
      <div className="lp-hero-copy">
        <p className="lp-over"><span className="lp-over-dot" aria-hidden="true" />{t(BRAND.meaning)}</p>
        <h1>{t("Know which bid to award, and what could go wrong,")} <span className="lp-mark-hl">{t("before you sign.")}</span></h1>
        <p className="lp-lead">{t("QUVI reads your bids, vendor papers and schedules, compares them fairly and shows the risks, with the source for every number.")}</p>
        <div className="lp-cta">
          <button onClick={() => go("signup")} id="lp-signup" className="lp-go">{t("Create account")} <Icon name="arrowRight" size={16} /></button>
          <button className="ghost lp-ghost-dark" onClick={() => go("signin")} id="lp-signin">{t("Sign in")}</button></div>
        <button type="button" className="link lp-sample" id="lp-demo" onClick={() => go("demo")}>{t("Try the sample project")} <Icon name="arrowRight" size={14} /></button>
        <ul className="lp-ticks">{ticks.map((x) => <li key={x}><Icon name="check" size={14} />{t(x)}</li>)}</ul>
      </div>
      <Showcase />
    </div>
    <div className="lp-in"><Stats /></div></section>
  );
}

const SCENE_DOCS: { name: string; icon: IconName }[] = [{ name: "Bid · Vendor A.pdf", icon: "file" }, { name: "Datasheet · MV panel.pdf", icon: "scan" }, { name: "Site schedule.xlsx", icon: "calendar" }];

/** The small animated picture beside the steps; `key` on the caller restarts its entrance each time the step changes. */
function StepScene({ i }: { i: number }) {
  const { t } = useApp();
  if (i === 0) return (
    <div className="lp-scene sc-upload"><div className="sc-tray"><Icon name="upload" size={22} /><span>{t("Drop files here")}</span></div>
      <ul>{SCENE_DOCS.map((d, k) => <li key={d.name} style={{ ["--k" as string]: k } as CSSProperties}><Icon name={d.icon} size={15} />{d.name}<Icon name="checkCircle" size={14} /></li>)}</ul>
      <span className="sc-prog" aria-hidden="true"><span /></span></div>);
  if (i === 1) return (
    <div className="lp-scene sc-agents"><ul>{AGENTS.map((a, k) => (
      <li key={a.name} style={{ ["--k" as string]: k } as CSSProperties}><Icon name={a.icon} size={17} /><span>{t(a.name)}</span></li>))}</ul></div>);
  if (i === 2) return (
    <div className="lp-scene sc-answer"><p className="sc-award"><Icon name="award" size={16} /><b>{t("Award to Vendor A")}</b></p>
      <ul>{HERO_ROWS.map((r, k) => (
        <li key={r.vendor} className={`tone-${r.tone}`} style={{ ["--k" as string]: k, ["--w" as string]: `${r.bar}%` } as CSSProperties}>
          <span>{r.vendor}</span><span className="sc-bar" aria-hidden="true"><span /></span><span className="num">{r.price}</span></li>))}</ul></div>);
  return (
    <div className="lp-scene sc-decide"><div className="sc-card"><p><b>{t("Award MV panels to Vendor A")}</b></p>
      <p className="small">{t("Recommended by Bid leveling · 1 condition")}</p>
      <span className="sc-stamp"><Icon name="checkCircle" size={16} />{t("Approved by the project lead")}</span></div>
      <p className="sc-log"><Icon name="link" size={13} />{t("Written to the tamper-evident log")}</p></div>);
}

function SectionHead({ id, kicker, hue, title, sub }: { id?: string; kicker: string; hue: string; title: string; sub?: string }) {
  const { t } = useApp();
  return (
    <div className="lp-head">
      <p className={`lp-kicker hue-${hue}`}>{kicker}</p>
      <h2 className="lp-h" id={id}>{t(title)}</h2>
      {sub && <p className="lp-sub">{t(sub)}</p>}
    </div>);
}

function Steps() {
  const { t } = useApp();
  const [on, setOn] = useState(0);
  const [hold, setHold] = useState(false);
  const { ref, seen } = useInView<HTMLDivElement>();
  useEffect(() => {
    if (!seen || hold) return;
    const id = setInterval(() => setOn((i) => (i + 1) % STEPS.length), STEP_MS);
    return () => clearInterval(id);
  }, [seen, hold]);
  const holdOn = { onPointerEnter: () => setHold(true), onPointerLeave: () => setHold(false), onFocus: () => setHold(true), onBlur: () => setHold(false) };
  return (
    <section className="lp-sec" id="how"><div className="lp-in">
      <SectionHead kicker={t("How it works")} hue="sky" title="From documents to a decision in four steps" />
      <div className="lp-steps-grid" ref={ref}>
        <ol className="lp-steps" {...holdOn} style={{ ["--p" as string]: (on + 1) / STEPS.length } as CSSProperties}>
          {STEPS.map((s, i) => (
            <li key={s.title}>
              <button type="button" className={`lp-step ${on === i ? "on" : ""} ${i < on ? "done" : ""}`} aria-pressed={on === i} onClick={() => setOn(i)}>
                <span className="lp-step-ic"><Icon name={s.icon} size={18} /></span>
                <span className="lp-step-tx"><span className="lp-step-n">{t("Step")} {i + 1}</span><b>{t(s.title)}</b><span>{t(s.text)}</span></span>
                {on === i && seen && !hold && <span className="lp-step-timer" aria-hidden="true" style={{ animationDuration: `${STEP_MS}ms` }} />}
              </button></li>))}
        </ol>
        <div className={`lp-stage-box st-${on}`} aria-live="off"><StepScene key={on} i={on} /></div>
      </div>
    </div></section>
  );
}

function Faq() {
  const { t } = useApp();
  return (
    <section className="lp-sec" id="faq"><div className="lp-in lp-faq-grid">
      <SectionHead kicker="FAQ" hue="teal" title="Questions, answered" sub="Short answers to what people ask first." />
      <div className="lp-faq">{FAQ.map((f) => (
        <details key={f.q}><summary><span>{t(f.q)}</span><span className="lp-plus" aria-hidden="true" /></summary><p>{t(f.a)}</p></details>))}</div>
    </div></section>
  );
}

function Footer() {
  const { t } = useApp();
  return (
    <footer className="lp-foot"><div className="lp-in">
      <span className="lp-foot-brand"><span className="lp-mark"><BrandLogo kind="icon" /></span>{`© ${new Date().getFullYear()} QUVI`}</span>
      <span className="lp-foot-tag">{t(BRAND.promise)}</span>
      <a href="/privacy">{t("Privacy notice")}</a>
    </div></footer>
  );
}

const CTA_EVENT: Record<AuthIntent, string> = { signup: "cta_signup", signin: "cta_signin", demo: "cta_demo" };

export function Landing({ go }: Go) {
  useEffect(() => { beacon("landing_view"); }, []);
  const track = (i: AuthIntent) => { beacon(CTA_EVENT[i]); go(i); };
  return (
    <div className="lp">
      <div className="lp-aurora" aria-hidden="true"><span className="a1" /><span className="a2" /><span className="a3" /></div>
      <Nav go={track} /><main id="main"><Hero go={track} /><div className="lp-dark"><Story /><Personas /></div><Bento /><Steps /><Faq /></main><Footer />
    </div>);
}
