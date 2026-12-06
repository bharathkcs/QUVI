/* eslint-disable @next/next/no-img-element -- static export, screenshots are plain files in /public */
"use client";
/** The public landing page shown at `/` to signed-out visitors: promise, product visuals, steps, the nine agents,
 *  proof numbers, trust, a sample result, FAQ, pricing placeholder and footer. Static, no network except /proof.json. */
import { ReactNode, useEffect, useRef, useState } from "react";
import { useApp } from "@/lib/app";
import { AGENTS, BENEFITS, FAQ, SAMPLE_ROWS, STEPS, TRUST } from "./landing-data";
import { Icon } from "./icons";
import { BrandLogo, BRAND } from "./x";
import { useProofNumbers } from "./landing-proof";

export type AuthIntent = "signin" | "signup" | "demo";
interface Go { go: (i: AuthIntent) => void }

/** Adds the "in" class once the block scrolls into view; without IntersectionObserver everything is simply shown. */
function Reveal({ children, className = "" }: { children: ReactNode; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [armed, setArmed] = useState(false);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const el = ref.current;
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches || document.documentElement.dataset.motion === "reduced";
    if (!el || calm || typeof IntersectionObserver === "undefined") return;
    setArmed(true);
    const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { setSeen(true); io.disconnect(); } }, { rootMargin: "0px 0px -8% 0px" });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  return <div ref={ref} className={`lp-rv ${armed ? "armed" : ""} ${seen ? "seen" : ""} ${className}`}>{children}</div>;
}

function Nav({ go }: Go) {
  const { t, rc } = useApp();
  const product = t(String(rc["content.product_name"] || "QUVI"));
  return (
    <header className="lp-nav"><div className="lp-in">
      <a href="#top" className="lp-brand" aria-label={product}><BrandLogo kind="wordmark" /></a>
      <nav aria-label={t("Page sections")} className="lp-links">
        <a href="#how">{t("How it works")}</a><a href="#agents">{t("Agents")}</a><a href="#trust">{t("Trust")}</a><a href="#faq">FAQ</a></nav>
      <span className="grow" />
      <button className="ghost sm" onClick={() => go("signin")}>{t("Sign in")}</button>
      <button className="sm" onClick={() => go("signup")}>{t("Create account")}</button>
    </div></header>
  );
}

function SampleCard() {
  const { t } = useApp();
  return (
    <div className="lp-card lp-sample" aria-label={t("Sample result")}>
      <div className="lp-sample-h"><span className="chip ok nodot"><Icon name="checkCircle" size={12} />{t("Can we award today?")}</span><span className="small muted">{t("Sample")}</span></div>
      <p className="lp-sample-q"><b>{t("Yes, with 1 condition.")}</b> {t("Vendor A is the lowest compliant bid that meets the site date.")}</p>
      <div className="lp-scroll" role="region" tabIndex={0} aria-label={t("Sample comparison")}><table className="lp-mini"><thead><tr><th scope="col">{t("Vendor")}</th><th scope="col">{t("Price")}</th><th scope="col">{t("Delivery")}</th><th scope="col">{t("Note")}</th></tr></thead>
        <tbody>{SAMPLE_ROWS.map((r) => (<tr key={r.vendor}><td>{r.vendor}</td><td className="num">{r.price}</td><td className="num">{r.days}</td>
          <td><span className={`chip nodot ${r.tone}`}>{t(r.note)}</span></td></tr>))}</tbody></table></div>
      <p className="small muted lp-sample-f"><Icon name="link" size={12} />{t("Every number links to a document, page and line.")}</p>
    </div>
  );
}

function Hero({ go }: Go) {
  const { t } = useApp();
  return (
    <section className="lp-hero" id="top"><div className="lp-in lp-hero-grid">
      <div>
        <p className="lp-over">{t(BRAND.meaning)}</p>
        <h1>{t("Know which bid to award, and what could go wrong, before you sign.")}</h1>
        <p className="lp-lead"><b>{t(BRAND.promise)}.</b> {t("QUVI reads your bids, vendor papers and schedules, compares them fairly and shows the risks, with the source for every number.")}</p>
        <div className="lp-cta">
          <button onClick={() => go("demo")} id="lp-demo">{t("Try the demo")} <Icon name="arrowRight" size={16} /></button>
          <button className="ghost" onClick={() => go("signin")} id="lp-signin">{t("Sign in")}</button></div>
        <p className="small muted">{t("No credit card needed. The sample project opens instantly.")}</p>
      </div>
      <SampleCard />
    </div></section>
  );
}

/** The screenshot for the theme in use (only one file is fetched). */
function Shot({ name, alt, small }: { name: string; alt: string; small?: boolean }) {
  const [theme] = useState(() => (typeof document !== "undefined" && document.documentElement.dataset.theme === "dark" ? "dark" : "light"));
  return (
    <figure className={`lp-shot ${small ? "lp-shot-s" : ""}`}>
      <img src={`/shots/${name}-desktop-${theme}.jpg`} alt={alt} width={1280} height={800} loading="lazy" decoding="async" /></figure>
  );
}

function Shots() {
  const { t } = useApp();
  return (
    <section className="lp-sec lp-shots-sec" aria-label={t("Product screenshots")}><div className="lp-in"><Reveal>
      <div className="lp-shots">
        <Shot name="home" alt={t("The home page: pending decisions and risks")} />
        <Shot name="package" alt={t("A bid package with the leveled comparison")} small />
      </div></Reveal></div></section>
  );
}

function Steps() {
  const { t } = useApp();
  return (
    <section className="lp-sec" id="how"><div className="lp-in"><h2 className="lp-h">{t("How it works")}</h2>
      <ol className="lp-steps">{STEPS.map((s, i) => (
        <li key={s.title}><Reveal><span className="lp-n">{i + 1}</span><Icon name={s.icon} size={20} /><h3>{t(s.title)}</h3><p>{t(s.text)}</p></Reveal></li>))}</ol>
    </div></section>
  );
}

function Agents() {
  const { t } = useApp();
  return (
    <section className="lp-sec lp-alt" id="agents"><div className="lp-in"><h2 className="lp-h">{t("Nine specialists, each with one job")}</h2>
      <ul className="lp-agents">{AGENTS.map((a) => (
        <li key={a.name}><Reveal className="lp-ag"><span className="lp-ic"><Icon name={a.icon} size={18} /></span>
          <div><h3>{t(a.name)}</h3><p>{t(a.text)}</p></div></Reveal></li>))}</ul>
    </div></section>
  );
}

function Proof() {
  const { t } = useApp();
  const nums = useProofNumbers();
  return (
    <section className="lp-sec" id="proof"><div className="lp-in"><h2 className="lp-h">{t("Why you can rely on it")}</h2>
      <div className="lp-benefits">{BENEFITS.map((b) => <Reveal key={b.title} className="lp-card"><h3>{t(b.title)}</h3><p>{t(b.text)}</p></Reveal>)}</div>
      {nums.length > 0 && <dl className="lp-nums" aria-label={t("Measured results")}>{nums.map((n) => (
        <div key={n.label}><dd className="num">{n.value}</dd><dt>{n.label}</dt></div>))}</dl>}
      <p className="small muted">{t("Numbers come from sealed test sets. The proof page shows how each was measured.")}</p>
    </div></section>
  );
}

function Trust() {
  const { t } = useApp();
  return (
    <section className="lp-sec lp-alt" id="trust"><div className="lp-in"><h2 className="lp-h">{t("Built to be trusted")}</h2>
      <ul className="lp-trust">{TRUST.map((x) => <li key={x.title}><Icon name="shield" size={16} /><div><h3>{t(x.title)}</h3><p>{t(x.text)}</p></div></li>)}</ul>
    </div></section>
  );
}

function Faq() {
  const { t } = useApp();
  return (
    <section className="lp-sec" id="faq"><div className="lp-in lp-narrow"><h2 className="lp-h">FAQ</h2>
      {FAQ.map((f) => <details key={f.q}><summary>{t(f.q)}</summary><p>{t(f.a)}</p></details>)}
    </div></section>
  );
}

function Pricing({ go }: Go) {
  const { t } = useApp();
  return (
    <section className="lp-sec lp-alt" id="pricing"><div className="lp-in lp-pricing">
      <div><h2 className="lp-h">{t("Pricing")}</h2><p>{t("Free while in preview. Team pricing is not set yet; tell us what you need.")}</p></div>
      <div className="lp-cta"><button onClick={() => go("signup")}>{t("Create a free account")}</button>
        <a className="btn ghost" href="mailto:hello@example.com">{t("Contact us")}</a></div>
    </div></section>
  );
}

function Footer() {
  const { t } = useApp();
  return (
    <footer className="lp-foot"><div className="lp-in"><span>{`QUVI · ${t(BRAND.meaning)}. ${t(BRAND.promise)}.`}</span>
      <a href="/privacy">{t("Privacy notice")}</a></div></footer>
  );
}

export function Landing({ go }: Go) {
  return (<div className="lp"><Nav go={go} /><main id="main"><Hero go={go} /><Shots /><Steps /><Agents /><Proof /><Trust /><Faq /><Pricing go={go} /></main><Footer /></div>);
}
