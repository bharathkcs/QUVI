"use client";
/** The package Overview tab: reads like a story. Where things stand and what to do next, the recommendation with the
 *  award controls and how it was decided as one assistant-style answer; then the timeline. */
import { useApp } from "@/lib/app";
import { niceDate } from "@/lib/humanize";
import { DecisionPanel, isStale, usePackageTrust } from "../decision";
import { Icon, IconName } from "../icons";
import { AwardCard } from "../views/leveling";
import { NOT_COMPARED } from "./pkg-data";
import type { PackageData } from "./pkg-hero";
import { AiCard, AiPoint, AiPoints } from "./ai-card";
import { usePaged } from "../table";
import { Section } from "../x";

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

function StoryIntro({ d }: { d: PackageData }) {
  const { t } = useApp();
  const s = storyFor(d, t);
  const head = s.head.toLowerCase();
  const points: AiPoint[] = s.steps.filter((x) => !head.includes(x.text.toLowerCase().slice(0, 60))).map((x) => ({ icon: x.icon, tone: x.tone, text: x.text, action: x.action && (x.action[1].startsWith("#")
    ? <button type="button" className="ghost sm" onClick={() => goTab(x.action?.[1].slice(1) || "")}>{t(x.action[0])}<Icon name="arrowRight" size={13} /></button>
    : <a className="btn ghost sm" href={x.action[1]}>{t(x.action[0])}<Icon name="arrowRight" size={13} /></a>) }));
  return <><p className={`ai-say tone-${s.tone}`} id="story-h">{s.head}</p><AiPoints points={points} /></>;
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
  const { tick, t } = useApp();
  const [trust, reloadTrust] = usePackageTrust(id, tick, !NOT_COMPARED.has(d.p.status));
  const award = d.dec.find((x) => x.type === "award" && x.subject.package_code === d.p.code);
  const done = () => { reload(); reloadTrust(); };
  return (
    <div className="pk2-over">
      <div className="pk2-full">
        {d.lev ? <AwardCard lev={d.lev} award={award} vendors={d.vendors} pkg={d.p} blocked={isStale(trust?.decision)} onDone={done} intro={<StoryIntro d={d} />}
          decision={trust ? <DecisionPanel trust={trust} onChange={done} /> : <div className="sk sk-decision" aria-hidden="true" />} />
          : <AiCard agent="Intake" label={t("Where things stand")}><StoryIntro d={d} /></AiCard>}
      </div>
      <div className="pk2-full"><Timeline d={d} /></div>
    </div>);
}
