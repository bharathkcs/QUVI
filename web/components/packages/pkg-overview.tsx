"use client";
/** The package Overview tab: reads like a story. Where things stand and what to do next, the recommendation with the
 *  award controls, the bids at a glance, then the suppliers, the timeline and the decision record on the side. */
import { inr } from "@/lib/api";
import { Fragment, useState } from "react";
import { useApp } from "@/lib/app";
import { niceDate } from "@/lib/humanize";
import type { LevelingEnvelope } from "@/lib/models";
import { DecisionPanel, isStale, usePackageTrust } from "../decision";
import { Icon, IconName } from "../icons";
import { AwardCard } from "../views/leveling";
import { VendorDrawer } from "../views/package-panels";
import { NOT_COMPARED } from "./pkg-data";
import type { PackageData } from "./pkg-hero";
import { SupplierAvatar, TrustBadge } from "./pkg-ui";
import { usePaged } from "../table";
import { Badge, Section } from "../x";

const goTab = (k: string) => { location.hash = k; };

interface Step { icon: IconName; tone: string; text: string; action?: [string, string] }

function storyFor(d: PackageData, t: (k: string) => string): { head: string; tone: string; steps: Step[] } {
  const { p, bids, answer } = d;
  if (p.awarded_vendor) return { head: `${t("Awarded to")} ${p.awarded_vendor}.`, tone: "ok",
    steps: [{ icon: "truck", tone: "teal", text: t("Delivery is now tracked in the Equipment tracker."), action: ["Open tracker", "/items/"] }] };
  if (NOT_COMPARED.has(p.status)) {
    const waiting = bids.not_yet_submitted;
    return { head: `${bids.bids.length} ${t(bids.bids.length === 1 ? "bid is in" : "bids are in")}${waiting.length ? `, ${waiting.length} ${t("still awaited")}` : ""}.`, tone: "info",
      steps: [
        ...(waiting.length ? [{ icon: "mail" as IconName, tone: "sky", text: `${t("Waiting for")} ${waiting.join(", ")}.`, action: ["Send reminders", "#invite"] as [string, string] }] : []),
        { icon: "lock", tone: "violet", text: t("Bids stay sealed until the deadline, then they are opened and compared automatically.") }] };
  }
  const steps: Step[] = [
    ...(answer?.blockers || []).map((b) => ({ icon: "xCircle" as IconName, tone: "rose", text: b, action: ["See questions to send", "#compare"] as [string, string] })),
    ...(answer?.conditions || []).slice(0, 4).map((c) => ({ icon: "alert" as IconName, tone: "amber", text: c })),
  ];
  if (answer?.can_award) steps.push({ icon: "checkCircle", tone: "green", text: t("Everything needed is in. Confirm the award below when you are ready.") });
  return { head: answer?.answer_text || t("Bids are compared. Review the recommendation below."), tone: answer?.can_award ? "ok" : "warn", steps };
}

function StoryCard({ d }: { d: PackageData }) {
  const { t } = useApp();
  const s = storyFor(d, t);
  return (
    <section className={`x-card pk-story tone-${s.tone}`} aria-labelledby="story-h">
      <div className="overline"><Icon name="flag" size={12} /> {t("Where things stand")}</div>
      <h2 id="story-h" className="pk-story-h">{s.head}</h2>
      {s.steps.length > 0 && <ul className="pk-steps">{s.steps.map((x, i) => (
        <li key={i}><span className={`ptile ${x.tone}`}><Icon name={x.icon} size={15} /></span><span className="grow">{x.text}</span>
          {x.action && (x.action[1].startsWith("#")
            ? <button type="button" className="ghost sm" onClick={() => goTab(x.action?.[1].slice(1) || "")}>{t(x.action[0])}<Icon name="arrowRight" size={13} /></button>
            : <a className="btn ghost sm" href={x.action[1]}>{t(x.action[0])}<Icon name="arrowRight" size={13} /></a>)}</li>))}</ul>}
    </section>);
}

/** Every bid as a bar: quoted price plus the added extras, so the gap between suppliers is visible at a glance. */
function PriceBars({ lev }: { lev: LevelingEnvelope }) {
  const { t } = useApp();
  const vs = lev.result.vendors.filter((v) => v.quoted_total != null);
  const max = Math.max(1, ...vs.map((v) => v.leveled_total ?? (v.quoted_total ?? 0) + v.adders.reduce((s, a) => s + (a.amount ?? 0), 0)));
  const rec = lev.result.recommended?.vendor;
  return (
    <section className="x-card pk-bars" aria-labelledby="bars-h">
      <div className="row space"><h2 id="bars-h" className="u-m0">{t("The bids at a glance")}</h2>
        <span className="pk-legend"><i className="q" />{t("Quoted")}<i className="a" />{t("Added extras")}</span></div>
      <ul>{vs.map((v) => { const added = v.adders.reduce((s, a) => s + (a.amount ?? 0), 0); const q = v.quoted_total ?? 0; return (
        <li key={v.vendor} className={v.vendor === rec ? "rec" : ""}>
          <span className="pk-bar-n"><SupplierAvatar name={v.vendor} /><span className="u-min0">{v.vendor}{v.vendor === rec && <span className="chip accent nodot"><Icon name="award" size={11} />{t("Recommended")}</span>}</span></span>
          <span className="pk-bar-t" aria-hidden="true"><span className="q" style={{ width: `${(q / max) * 100}%` }} /><span className="a" style={{ width: `${(added / max) * 100}%` }} /></span>
          <span className="pk-bar-v">{v.leveled_total != null ? <b>{inr(v.leveled_total)}</b> : <span className="na">{t("Not comparable yet")}</span>}
            <span className="small muted">{inr(q)} {t("quoted")}{added > 0 ? ` + ${inr(added)}` : ""}</span></span>
        </li>); })}</ul>
    </section>);
}

/** Every supplier in one table. "View checks" opens that supplier's checks inline, directly under its row. */
function SupplierTable({ d }: { d: PackageData }) {
  const { t, locale } = useApp();
  const [open, setOpen] = useState<string | null>(null);
  const levBy = Object.fromEntries((d.lev?.result.vendors || []).map((v) => [v.vendor, v]));
  const bidBy = Object.fromEntries(d.bids.bids.map((b) => [b.vendor, b]));
  const rec = d.lev?.result.recommended?.vendor;
  const names = Array.from(new Set([...d.vendors.map((v) => v.name), ...d.bids.bids.map((b) => b.vendor)]));
  if (!names.length) return null;
  return (
    <Section id="suppliers" title={t("Suppliers")} total={names.length}>
      <table className="x-table">
        <thead><tr><th>{t("Supplier")}</th><th>{t("Supplier checks")}</th><th className="num">{t("True price")}</th><th>{t("Delivery")}</th><th>{t("Bid received")}</th><th /></tr></thead>
        <tbody>{names.map((n) => { const v = d.vendors.find((x) => x.name === n); const lv = levBy[n]; const b = bidBy[n]; const isOpen = open === n; return (
          <Fragment key={n}>
            <tr className={isOpen ? "open" : ""}>
              <td><b>{n}</b>{n === rec && <> <Badge tone="neutral">{t("Recommended")}</Badge></>}</td>
              <td>{v ? <TrustBadge label={v.label} /> : <span className="na">{t("Not checked yet")}</span>}</td>
              <td className="num tnum">{lv?.leveled_total != null ? <b>{inr(lv.leveled_total)}</b> : <span className="na">{lv ? t("Not comparable yet") : b ? t("Bid sealed") : t("No bid yet")}</span>}</td>
              <td>{lv?.delivery_weeks ? `${lv.delivery_weeks} ${t("weeks")}` : <span className="na">{t("Not stated")}</span>}</td>
              <td className="nowrap">{b ? new Date(b.received_at).toLocaleDateString(locale, { day: "numeric", month: "short", year: "numeric" }) : <span className="na">{t("Not yet")}</span>}</td>
              <td className="num">{v?.id && <button className="ghost sm" data-vendor={v.id} aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : n)}>
                {t(isOpen ? "Hide checks" : "View checks")}<Icon name={isOpen ? "chevronUp" : "chevronDown"} size={13} /></button>}</td>
            </tr>
            {isOpen && v?.id && <tr className="detail-row"><td colSpan={6}><div className="row-detail"><VendorDrawer vid={v.id} /></div></td></tr>}
          </Fragment>); })}</tbody>
      </table>
    </Section>);
}

function Timeline({ d }: { d: PackageData }) {
  const { t } = useApp();
  const ev: [string, string][] = [
    ...d.bids.bids.map((b) => [b.received_at, `${t("Bid received from")} ${b.vendor}${b.late ? ` (${t("late")})` : ""}`] as [string, string]),
    ...(d.p.deadline ? [[d.p.deadline, t("Bid deadline")] as [string, string]] : []),
    ...d.clar.map((c) => [c.created_at, `${t("Question")}: ${c.question.slice(0, 90)}`] as [string, string]),
  ].sort((a, b) => b[0].localeCompare(a[0]));
  const { slice, pager } = usePaged(ev, 10, "events");
  if (!ev.length) return null;
  return (
    <Section id="timeline" title={t("Timeline")} total={ev.length + (d.p.awarded_vendor ? 1 : 0)}>
      <table className="x-table">
        <thead><tr><th className="u-w-160">{t("Date")}</th><th>{t("What happened")}</th></tr></thead>
        <tbody>
          {d.p.awarded_vendor && <tr><td className="muted">{t("Latest")}</td><td><b>{t("Awarded to")} {d.p.awarded_vendor}</b></td></tr>}
          {slice.map(([at, text], i) => <tr key={`${at}-${i}`}><td className="nowrap muted">{niceDate(at)}</td><td>{text}</td></tr>)}</tbody>
      </table>
      {pager}
    </Section>);
}

export function OverviewTab({ id, d, reload }: { id: string; d: PackageData; reload: () => void }) {
  const { tick } = useApp();
  const [trust, reloadTrust] = usePackageTrust(id, tick, !NOT_COMPARED.has(d.p.status));
  const award = d.dec.find((x) => x.type === "award" && x.subject.package_code === d.p.code);
  const done = () => { reload(); reloadTrust(); };
  return (
    <div className="x-stack">
      <StoryCard d={d} />
      {d.lev && <AwardCard lev={d.lev} award={award} vendors={d.vendors} pkg={d.p} blocked={isStale(trust?.decision)} onDone={done} />}
      {d.lev && <PriceBars lev={d.lev} />}
      <SupplierTable d={d} />
      {d.lev && (trust ? <DecisionPanel trust={trust} onChange={done} /> : <div className="sk sk-decision" aria-hidden="true" />)}
      <Timeline d={d} />
    </div>);
}
