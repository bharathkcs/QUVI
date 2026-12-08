"use client";
/** Landing feature tiles ("bento") with a small looping animation each. Pure CSS motion; under reduced motion every
 *  tile shows its final frame. */
import { CSSProperties, ReactNode } from "react";
import { useApp } from "@/lib/app";
import { Icon, IconName } from "./icons";

const v = (o: Record<string, string | number>) => o as CSSProperties;

function Tile({ hue, span, icon, title, text, children }: { hue: string; span?: boolean; icon: IconName; title: string; text: string; children: ReactNode }) {
  const { t } = useApp();
  return (
    <li className={`bt hue-${hue} ${span ? "wide" : ""}`}>
      <div className="bt-art" aria-hidden="true">{children}</div>
      <div className="bt-tx"><span className="bt-ic"><Icon name={icon} size={16} /></span><h3>{t(title)}</h3><p>{t(text)}</p></div>
    </li>);
}

function ArtLevel() {
  const { t } = useApp();
  const rows: [string, number, string][] = [["Vendor A", 70, "ok"], ["Vendor B", 62, "warn"], ["Vendor C", 88, "sky"]];
  return (<div className="ba-level">{rows.map(([n, w, tone], k) => (
    <div key={n} className={`ba-row ${tone}`} style={v({ "--k": k, "--w": `${w}%` })}><span>{n}</span><span className="ba-bar"><span /><i className="ba-extra" /></span></div>))}
    <span className="ba-chip"><Icon name="alert" size={12} />{t("+ freight, + taxes")}</span></div>);
}
function ArtSpec() {
  const rows: [string, boolean][] = [["Rated voltage 11 kV", true], ["IP rating IP54", true], ["Busbar copper", false], ["Short-circuit 25 kA", true]];
  return (<ul className="ba-spec">{rows.map(([n, ok], k) => (
    <li key={n} className={ok ? "ok" : "bad"} style={v({ "--k": k })}><Icon name={ok ? "checkCircle" : "xCircle"} size={14} />{n}</li>))}</ul>);
}
function ArtLead() {
  const { t } = useApp();
  return (<div className="ba-lead"><div className="ba-axis"><span className="ba-range" /><span className="ba-need"><Icon name="flag" size={11} /></span><span className="ba-dot" /></div>
    <div className="ba-lbl"><span>{t("Earliest")}</span><span>{t("Site needs it")}</span><span>{t("Likely")}</span></div></div>);
}
function ArtWatch() {
  const { t } = useApp();
  return (<div className="ba-watch"><span className="ba-globe"><Icon name="globe" size={64} /><i className="p1" /><i className="p2" /><i className="p3" /></span>
    <span className="ba-ev e1"><Icon name="ship" size={12} />{t("Port congestion")}</span><span className="ba-ev e2"><Icon name="alert" size={12} />{t("Cyclone warning")}</span></div>);
}
function ArtSuppliers() {
  const { t } = useApp();
  return (<div className="ba-sup"><span className="ba-env k0"><Icon name="mail" size={16} /></span><span className="ba-env k1"><Icon name="mail" size={16} /></span>
    <span className="ba-env k2"><Icon name="mail" size={16} /></span><span className="ba-in"><Icon name="building" size={18} />{t("Supplier portal")}</span></div>);
}
function ArtLang() {
  return (<div className="ba-lang"><span className="ba-bub b0">Which bid is lowest?</span><span className="ba-bub b1">எந்த ஏலம் குறைவு?</span>
    <span className="ba-bub b2">सबसे कम बोली कौन सी है?</span></div>);
}
function ArtApprove() {
  const { t } = useApp();
  return (<div className="ba-ok"><span className="ba-stamp"><Icon name="checkCircle" size={14} />{t("Approved")}</span>
    <span className="ba-log"><Icon name="history" size={12} />{t("Kept on the record")}</span></div>);
}

export function Bento() {
  const { t } = useApp();
  return (
    <section className="lp-sec" id="features"><div className="lp-in">
      <div className="lp-head">
        <p className="lp-kicker hue-teal">{t("What you get")}</p>
        <h2 className="lp-h">{t("One desk for the whole award, from first bid to delivery")}</h2>
        <p className="lp-sub">{t("Everything a package needs, checked by specialists and explained in plain words.")}</p>
      </div>
      <ul className="bento">
        <Tile hue="iris" span icon="scale" title="Bids on the same footing" text="Prices, scope and terms lined up. Missing freight, taxes and exclusions are added back before anything is ranked."><ArtLevel /></Tile>
        <Tile hue="violet" icon="checkCircle" title="Datasheet against spec" text="Clause by clause, with every mismatch flagged."><ArtSpec /></Tile>
        <Tile hue="sky" icon="clock" title="Realistic lead times" text="A likely range against the day the site needs it."><ArtLead /></Tile>
        <Tile hue="teal" icon="globe" title="Global watch" text="Ports, strikes, weather and sanctions that could hit your orders."><ArtWatch /></Tile>
        <Tile hue="amber" icon="users" title="Suppliers in one place" text="Invite suppliers, collect bids and send questions by Gmail."><ArtSuppliers /></Tile>
        <Tile hue="pink" span icon="ask" title="Ask in your language" text="Ask about any package in English, Tamil or Hindi and get an answer with its sources."><ArtLang /></Tile>
        <Tile hue="green" icon="shield" title="A person approves" text="Nothing is awarded without you. Every decision is kept."><ArtApprove /></Tile>
      </ul>
    </div></section>);
}
