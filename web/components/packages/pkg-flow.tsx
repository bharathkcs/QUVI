"use client";
/** "What to do next" for one package: the five steps from inviting suppliers to the award, which are done,
 *  which one is now, and one button that takes you to the right tab for it. */
import { useApp } from "@/lib/app";
import { Icon, IconName } from "../icons";
import { NOT_COMPARED } from "./pkg-data";
import type { PackageData } from "./pkg-hero";

interface Step { key: string; icon: IconName; title: string; done: boolean; now: string; action: string; tab: string }

const goTab = (k: string) => { location.hash = k; };

function steps(d: PackageData, links: boolean, t: (k: string) => string): Step[] {
  const invited = d.bids.tracker.length, got = d.bids.bids.length, opened = !NOT_COMPARED.has(d.p.status);
  const waiting = d.clar.filter((c) => !c.answer).length, drafts = d.lev?.result.clarification_drafts.length ?? 0;
  const asked = waiting > 0 ? `${waiting} ${t(waiting === 1 ? "question is" : "questions are")} ${t("waiting for an answer. Answer them so the bids compare fairly.")}`
    : `${t("QUVI suggests")} ${drafts} ${t(drafts === 1 ? "question" : "questions")} ${t("for the suppliers. Send them, or record the replies you already have.")}`;
  return [
    { key: "invite", icon: "send", title: t("Invite suppliers"), done: invited > 0 || got > 0, tab: links ? "invite" : "bids",
      now: t("Send each supplier a private bid link. They do not need an account."), action: t("Invite suppliers") },
    { key: "bids", icon: "mail", title: t("Collect bids"), done: opened && got > 0, tab: "bids",
      now: `${got} ${t(got === 1 ? "bid received" : "bids received")}${invited ? ` ${t("from")} ${invited} ${t("invited")}` : ""}. ${t("Bids stay sealed until the deadline, then QUVI opens and compares them.")}`,
      action: t("See bids") },
    { key: "compare", icon: "scale", title: t("Compare bids"), done: !!d.lev, tab: "compare",
      now: t("QUVI is comparing the bids on the same basis. This takes a minute or two."), action: t("Open the comparison") },
    { key: "questions", icon: "ask", title: t("Clear questions"), done: !!d.lev && waiting === 0 && (drafts === 0 || d.clar.length > 0), tab: "questions",
      now: asked, action: t(waiting > 0 ? "Answer questions" : "See the questions") },
    { key: "award", icon: "award", title: t("Award"), done: !!d.p.awarded_vendor, tab: "overview",
      now: t("Read QUVI's recommendation below and confirm the award."), action: "" },
  ];
}

export function PackageFlow({ d }: { d: PackageData }) {
  const { t, feature } = useApp();
  const list = steps(d, feature("bid_links"), t);
  const at = list.findIndex((s) => !s.done);
  const cur = at >= 0 ? list[at] : null;
  return (
    <section className="x-card pf" aria-label={t("What to do next")}>
      <ol className="pf-steps">{list.map((s, i) => (
        <li key={s.key} className={s.done ? "done" : i === at ? "now" : ""} aria-current={i === at ? "step" : undefined}>
          <span className="pf-dot" aria-hidden="true">{s.done ? <Icon name="check" size={13} /> : i + 1}</span>
          <span className="pf-lbl">{s.title}{s.done && <span className="sr-only"> ({t("done")})</span>}</span></li>))}</ol>
      <div className="pf-next">{cur ? <>
        <span className="pf-ic" aria-hidden="true"><Icon name={cur.icon} size={18} /></span>
        <div className="grow u-min0"><b>{t("Next step")}: {cur.title}</b><p className="small">{cur.now}</p></div>
        {cur.action && <button type="button" onClick={() => goTab(cur.tab)}>{cur.action}<Icon name="arrowRight" size={14} /></button>}</>
        : <><span className="pf-ic done" aria-hidden="true"><Icon name="checkCircle" size={18} /></span>
          <div className="grow"><b>{t("All steps are done.")}</b><p className="small">{t("Awarded to")} {d.p.awarded_vendor}.</p></div></>}</div>
    </section>);
}
