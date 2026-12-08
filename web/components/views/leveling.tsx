"use client";
/** The leveled bid comparison for a package. `AwardCard` is the recommendation with the award controls (Overview tab);
 *  `Leveling` is the hidden-text notice, comparison table and drafted questions (Compare tab). */
import { ReactNode, useEffect, useState } from "react";
import { api, ApiError, beacon, errorText, inr } from "@/lib/api";
import { useApp } from "@/lib/app";
import { confidenceWord } from "@/lib/humanize";
import type { LevelingEnvelope, PackageRow, PendingDecision, VendorRow } from "@/lib/models";
import { useAssistant } from "../assistant";
import { Icon, IconName } from "../icons";
import { Panel, Tip } from "../ui";
import { SupplierAvatar, TrustBadge } from "../packages/pkg-ui";
import { AiCard } from "../packages/ai-card";
import { CompareBoard } from "../packages/compare";
import { usePaged } from "../table";

const QUESTIONS_PAGE = 5;

type LevResult = LevelingEnvelope["result"];
type LevVendor = LevResult["vendors"][number];
type Recommended = NonNullable<LevResult["recommended"]>;
const INPUTS_CHANGED = "The inputs changed after this recommendation. Approve the new inputs first.";

interface LevelingProps { lev: LevelingEnvelope; award?: PendingDecision; vendors: VendorRow[]; pkg: PackageRow; onDone: () => void; blocked?: boolean }

/** Award state for the confirm button and the "choose a different supplier" form, including the reason and red-flag rules. */
function useAward({ lev, award, vendors, onDone, blocked }: Pick<LevelingProps, "lev" | "award" | "vendors" | "onDone"> & { blocked: boolean }) {
  const { t, toast } = useApp();
  const rec = lev.result.recommended;
  const vs = lev.result.vendors.filter((v) => v.quoted_total != null);
  const label = Object.fromEntries(vendors.map((v) => [v.name, v.label]));
  const [other, setOther] = useState(rec?.vendor || "");
  const [reason, setReason] = useState("");
  const [ack, setAck] = useState(false);
  const isRisky = (v: string) => (label[v] || vs.find((x) => x.vendor === v)?.trust_label) === "HIGH_RISK";
  const minReason = (v: string) => (isRisky(v) ? 20 : rec && v !== rec.vendor ? 10 : 0);       // BR: other vendor / HIGH_RISK needs a typed reason
  const doAward = async (chosen: string) => {
    if (blocked) { toast(t(INPUTS_CHANGED), "bad"); return; }
    if (reason.trim().length < minReason(chosen)) {
      toast(t(isRisky(chosen) ? "A high-risk supplier needs a reason of at least 20 characters." : "Please give a reason of at least 10 characters."), "bad"); return;
    }
    if (isRisky(chosen) && !ack) { toast(t("Confirm that you accept the supplier's red flags."), "bad"); return; }
    try { await api("/decisions", { method: "POST", body: { decision_id: award?.id, chosen, reason: reason || null } }); beacon("decision", { type: "award" });
      toast(t("Award confirmed. Lead time and delivery risk are being updated."), "ok"); onDone(); }
    catch (e) {
      const changed = e instanceof ApiError && e.status === 409 && (e.data as { reason?: string } | null)?.reason === "inputs_changed";
      toast(changed ? t(INPUTS_CHANGED) : errorText(e), "bad");
      if (changed) onDone();
    }
  };
  return { vs, label, other, setOther, reason, setReason, ack, setAck, otherRisk: isRisky(other), reasonOk: reason.trim().length >= minReason(other), doAward };
}

type AwardState = ReturnType<typeof useAward>;

interface OtherFormProps { rec: Recommended; a: AwardState; blocked: boolean }

function ChooseOther({ rec, a, blocked }: OtherFormProps) {
  const { t } = useApp();
  return (
    <div className="rec-other">
      <label>{t("Supplier")}<select id="other-v" aria-label="Vendor to award" value={a.other}
        onChange={(e) => a.setOther(e.target.value)}>{a.vs.map((v) => <option key={v.vendor}>{v.vendor}</option>)}</select></label>
      <label className="u-flex-2">{t("Reason")} <span className="muted">({a.reason.trim().length}/{a.otherRisk ? 20 : 10} {t("characters minimum")})</span>
        <input aria-label="Reason" placeholder={t("Why this supplier instead of the recommendation?")} value={a.reason} onChange={(e) => a.setReason(e.target.value)} /></label>
      <button className="ghost" id="choose-other" disabled={blocked || a.other === rec.vendor || !a.reasonOk || (a.otherRisk && !a.ack)} onClick={() => a.doAward(a.other)}>{t("Award to this supplier")}</button>
      {a.otherRisk && <label className="row check-line" id="other-why"><input type="checkbox" checked={a.ack} onChange={(e) => a.setAck(e.target.checked)} />
        <span><b>{t("This supplier is high risk.")}</b> {t("I have read the red flags and accept them.")}</span></label>}
    </div>
  );
}

function AskChips({ rec, vs }: { rec: Recommended; vs: LevVendor[] }) {
  const { t, feature } = useApp();
  const { ask } = useAssistant();
  if (!feature("ask_why")) return null;
  const other = vs.find((v) => v.vendor !== rec.vendor);
  const qs = [other ? `Why not ${other.vendor}?` : null, "How was the true price worked out?", "What should I check before awarding?"].filter(Boolean) as string[];
  return (
    <div className="rec-ask"><p className="rec-ask-h"><Icon name="sparkles" size={14} />{t("Ask AI about this recommendation")}</p>
      <div className="rec-ask-qs">{qs.map((q) => <button key={q} className="as-chip" onClick={() => ask(q)}>{t(q)}</button>)}</div></div>);
}

interface RecProps { rec: Recommended; lev: LevelingEnvelope; award?: PendingDecision; pkg: PackageRow; blocked: boolean; a: AwardState; intro?: ReactNode }

function AwardActions({ rec, award, pkg, blocked, a }: Omit<RecProps, "lev" | "intro">) {
  const { t } = useApp();
  const [choosing, setChoosing] = useState(false);
  if (!award) return pkg.awarded_vendor ? <div className="rec-done">
    <Icon name="checkCircle" size={18} />{t("Awarded to")} <b>{pkg.awarded_vendor}</b>{pkg.award_reason ? <span className="muted"> · {pkg.award_reason}</span> : null}</div> : null;
  return (
    <>
      <div className="rec-actions">
        <button id="confirm-award" disabled={blocked} aria-describedby={blocked ? "stale-banner" : "rec-lock"} onClick={() => a.doAward(rec.vendor)}><Icon name="check" size={15} />{t("Confirm award to")} {rec.vendor}</button>
        <button className="ghost" type="button" aria-expanded={choosing} onClick={() => setChoosing(!choosing)}>{t("Choose a different supplier")}</button>
      </div>
      <p className="rec-lock" id="rec-lock"><Icon name="lock" size={13} />{t("Nothing is awarded until you confirm. Your name is recorded with the decision.")}</p>
      {choosing && <ChooseOther rec={rec} a={a} blocked={blocked} />}
    </>);
}

interface StoryStep { icon: IconName; hue: string; title: string; text: ReactNode }

const NAMES_SHOWN = 2;

/** "A, B and 3 more": stays one short line however many suppliers bid. */
function namesUpTo(names: string[], t: (k: string) => string): string {
  if (names.length <= NAMES_SHOWN + 1) return names.join(", ");
  return `${names.slice(0, NAMES_SHOWN).join(", ")} ${t("and")} ${names.length - NAMES_SHOWN} ${t("more")}`;
}

/** The spread of quoted prices, lowest and highest only, so 3 bids and 30 bids read the same. */
function quoteRange(quoted: LevVendor[], t: (k: string) => string): ReactNode {
  if (!quoted.length) return t("No priced bids yet.");
  const by = [...quoted].sort((x, y) => (x.quoted_total ?? 0) - (y.quoted_total ?? 0));
  const lo = by[0], hi = by[by.length - 1];
  if (lo === hi) return <>{t("Quoted")} <b>{inr(lo.quoted_total)}</b>.</>;
  return <>{t("Quotes from")} <b>{inr(lo.quoted_total)}</b> ({lo.vendor}) {t("to")} <b>{inr(hi.quoted_total)}</b> ({hi.vendor}).</>;
}

/** The long reasoning as short points, one sentence each, instead of a paragraph. */
function Reasoning({ text }: { text: string }) {
  const { t } = useApp();
  const parts = text.split(/(?<=[.;])\s+(?=[A-Z0-9])/).map((x) => x.trim().replace(/;$/, ".")).filter(Boolean);
  return (
    <details className="rs-more"><summary>{t("Read the full reasoning")}</summary>
      <ul className="rs-reasons">{parts.map((x, i) => <li key={i}>{x}</li>)}</ul></details>);
}

/** How the recommendation was reached, told in four steps from the bids themselves. */
function storySteps(rec: Recommended, vs: LevVendor[], label: Record<string, string>, t: (k: string) => string): StoryStep[] {
  const quoted = vs.filter((v) => v.quoted_total != null);
  const gaps = vs.filter((v) => v.adders.length > 0);
  const priced = [...vs].filter((v) => v.leveled_total != null).sort((x, y) => (x.leveled_total ?? 0) - (y.leveled_total ?? 0));
  const second = priced.find((v) => v.vendor !== rec.vendor);
  const me = vs.find((v) => v.vendor === rec.vendor);
  const gap = me?.leveled_total && second?.leveled_total ? ((second.leveled_total - me.leveled_total) / me.leveled_total) * 100 : null;
  const verified = vs.filter((v) => (label[v.vendor] || v.trust_label) === "VERIFIED").length;
  const unpriced = priced.length < quoted.length ? quoted.length - priced.length : 0;
  return [
    { icon: "file", hue: "iris", title: `${t("Read")} ${quoted.length} ${t(quoted.length === 1 ? "bid" : "bids")}`, text: quoteRange(quoted, t) },
    { icon: "plus", hue: "amber", title: gaps.length ? t("Added back what was left out") : t("Nothing was left out"),
      text: gaps.length ? `${namesUpTo(gaps.map((v) => `${v.vendor} (${v.adders.length} ${t(v.adders.length === 1 ? "item" : "items")})`), t)}.`
        + (unpriced ? ` ${unpriced} ${t(unpriced === 1 ? "bid needs" : "bids need")} ${t("an answer before it can be compared.")}` : "")
        : t("Every bid priced the full scope, so they compare as quoted.") },
    { icon: "scale", hue: "violet", title: t("Compared on the same basis"),
      text: <>{rec.vendor} {t("is lowest at")} <b>{inr(me?.leveled_total)}</b>{gap != null && second ? <>, <b>{gap.toFixed(1)}%</b> {t("below")} {second.vendor}</> : null}.</> },
    { icon: "shield", hue: "teal", title: t("Checked the suppliers"),
      text: `${verified} ${t("of")} ${vs.length} ${t("suppliers verified")}${label[rec.vendor] ? `; ${rec.vendor}: ${t(label[rec.vendor] === "VERIFIED" ? "verified" : "needs review")}` : ""}.` },
  ];
}

function Story({ steps }: { steps: StoryStep[] }) {
  const { t } = useApp();
  return (
    <div className="rs-story"><h3>{t("How I got there")}</h3>
      <ol>{steps.map((s, i) => (
        <li key={s.title} className={`hue-${s.hue}`} style={{ ["--i" as string]: i } as React.CSSProperties}>
          <span className="rs-dot"><Icon name={s.icon} size={14} /></span>
          <div className="u-min0"><b>{s.title}</b><p>{s.text}</p></div></li>))}</ol>
    </div>);
}

interface Kpi { k: string; v: ReactNode; tone?: string; tip?: string }

/** The four figures that matter for the recommended bid, in one row. */
function recKpis(rec: Recommended, vs: LevVendor[], conf: { label: string; tone: string }, t: (k: string) => string): Kpi[] {
  const me = vs.find((v) => v.vendor === rec.vendor);
  const high = Math.max(...vs.map((v) => v.leveled_total || 0));
  const saving = me?.leveled_total ? high - me.leveled_total : 0;
  return [
    { k: t("True price"), v: inr(me?.leveled_total), tip: t("Quoted price plus everything the supplier left out.") },
    { k: t("Saving vs highest"), v: saving > 0 ? inr(saving) : t("None"), tone: saving > 0 ? "ok" : "" },
    { k: t("Delivery"), v: me?.delivery_weeks ? `${me.delivery_weeks} ${t("weeks")}` : t("Not stated") },
    { k: t("Confidence"), v: <span className={`chip nodot ${conf.tone}`}>{t(conf.label)}</span>, tip: t("How complete and consistent the bid documents were. Low confidence means check the figures before awarding.") },
  ];
}

/** Who is recommended and why, in one line, with the key figures beside it. */
function RecHero({ rec, vs, trustLabel, conf }: { rec: Recommended; vs: LevVendor[]; trustLabel: string; conf: { label: string; tone: string } }) {
  const { t } = useApp();
  const n = vs.length;
  return (
    <header className="rx-hero">
      <div className="rx-id"><span className="rx-ring"><SupplierAvatar name={rec.vendor} lg /></span>
        <div className="u-min0">
          <span className="rx-eyebrow rx-live"><span className="rx-pulse" aria-hidden="true" /><Icon name="sparkles" size={12} />{t("QUVI recommends")} · {t("Bid leveling")}</span>
          <h2>{rec.vendor}</h2>
          <div className="rx-tags">{trustLabel && <TrustBadge label={trustLabel} />}
            <span className="chip accent nodot"><Icon name="award" size={11} />{t("Best of")} {n} {t(n === 1 ? "bid" : "bids")}</span></div>
          <p className="rx-why">{rec.reason}.</p></div></div>
      <dl className="rx-kpis">{recKpis(rec, vs, conf, t).map((x) => (
        <div key={x.k}><dt>{x.k}{x.tip && <Tip text={x.tip} />}</dt><dd className={x.tone ? `tone-${x.tone}` : ""}>{x.v}</dd></div>))}</dl>
    </header>);
}

/** The terms the recommended supplier offered, one line each. */
function RecTerms({ rec, vs }: { rec: Recommended; vs: LevVendor[] }) {
  const { t } = useApp();
  const me = vs.find((v) => v.vendor === rec.vendor);
  const term = (cat: string) => me?.conditions.find((c) => c.category === cat)?.text;
  const rows: [IconName, string, string | undefined][] = [["clock", t("Validity"), term("validity")], ["shield", t("Warranty"), term("warranty")],
    ["wallet", t("Payment"), term("payment_terms")], ["trend", t("Price changes"), term("price_escalation")]];
  return (
    <section className="rx-sec"><h3>{t("Terms offered")}</h3>
      <ul className="rx-terms">{rows.map(([ic, k, v]) => <li key={k}><Icon name={ic} size={14} /><span>{k}</span><b>{v || <span className="na">{t("Not stated")}</span>}</b></li>)}</ul>
    </section>);
}

/** The recommendation as one story: who and why (with the figures), how it was reached, what to settle before the award
 *  and the terms; then how it was decided, the award buttons and the questions to ask. */
function RecommendationCard({ rec, lev, award, pkg, blocked, a, intro, decision }: RecProps & { decision?: ReactNode }) {
  const { t } = useApp();
  const conf = confidenceWord(lev.confidence);
  const trustLabel = a.label[rec.vendor] || a.vs.find((v) => v.vendor === rec.vendor)?.trust_label || "";
  return (
    <section className="x-card rx pk-rec" id="recommendation" aria-label={t("Recommendation")}>
      <RecHero rec={rec} vs={a.vs} trustLabel={trustLabel} conf={conf} />
      <div className="rx-body">
        <div className="rx-main">
          <Story steps={storySteps(rec, a.vs, a.label, t)} />
          {rec.narrative && <Reasoning text={rec.narrative} />}
        </div>
        <div className="rx-side">
          {intro && <section className="rx-sec rx-before"><h3>{t("Before you award")}</h3>{intro}</section>}
          <RecTerms rec={rec} vs={a.vs} />
        </div>
      </div>
      {decision}
      <footer className="rx-foot"><AwardActions rec={rec} award={award} pkg={pkg} blocked={blocked} a={a} /><AskChips rec={rec} vs={a.vs} /></footer>
    </section>
  );
}

/** The Gmail mark, drawn inline (no external image), used on the "Open in Gmail" buttons. */
function GmailMark() {
  return (
    <svg className="gm-mark" viewBox="0 0 24 18" width="16" height="12" aria-hidden="true">
      <path fill="#4285F4" d="M1.6 18h3.8V8.7L0 4.6v11.8C0 17.3.7 18 1.6 18z" />
      <path fill="#34A853" d="M18.6 18h3.8c.9 0 1.6-.7 1.6-1.6V4.6l-5.4 4.1z" />
      <path fill="#FBBC04" d="M18.6 1.6v7.1L24 4.6V2.4c0-2-2.3-3.1-3.9-1.9z" />
      <path fill="#EA4335" d="M5.4 8.7V1.6L12 6.5l6.6-4.9v7.1L12 13.6z" />
      <path fill="#C5221F" d="M0 2.4v2.2l5.4 4.1V1.6L3.9.5C2.3-.7 0 .4 0 2.4z" />
    </svg>);
}

interface Draft { who: string; text: string; to: string }
interface MailCtx { subject: string; pkgLabel: string; ref: string; sender: string; project: string; all: Draft[] }

const REPLY_DAYS = 3;

/** A complete, polite email to one supplier with every open question for that supplier, numbered. */
function mailBody(d: Draft, m: MailCtx, t: (k: string) => string): string {
  const qs = m.all.filter((x) => x.who === d.who);
  const by = new Date(Date.now() + REPLY_DAYS * 86_400_000).toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" });
  return [
    `${t("Hi")} ${d.who || t("team")}${d.who ? ` ${t("team")}` : ""},`, "",
    `${t("Good day. Thank you for your bid for")} ${m.pkgLabel}${m.ref ? ` (${t("reference")} ${m.ref})` : ""}.`, "",
    t("Before we complete our evaluation, could you please clarify the following:"), "",
    ...qs.map((x, i) => `${i + 1}. ${x.text}`), "",
    `${t("A short written reply by")} ${by} ${t("would help us keep to the award schedule. If any figure changes, please also send the revised page of your bid.")}`, "",
    t("Thank you and regards,"), m.sender, m.project,
  ].filter((l, i, arr) => !(l === "" && arr[i - 1] === "")).join("\n").trim();
}

const gmailUrl = (to: string, subject: string, body: string) =>
  `https://mail.google.com/mail/?view=cm&fs=1&to=${encodeURIComponent(to)}&su=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
const mailtoUrl = (to: string, subject: string, body: string) => `mailto:${encodeURIComponent(to)}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;

function DraftActions({ d, m }: { d: Draft; m: MailCtx }) {
  const { t, toast } = useApp();
  const body = mailBody(d, m, t);
  const copy = () => { navigator.clipboard?.writeText(body); toast(t("Email copied."), "ok"); };
  const who = d.who || t("the supplier");
  return (
    <span className="qd-acts">
      <button type="button" className="ghost sm" aria-label={`${t("Copy the email to")} ${who}`} onClick={copy}><Icon name="copy" size={13} />{t("Copy")}</button>
      <a className="btn ghost sm" href={gmailUrl(d.to, m.subject, body)} target="_blank" rel="noopener noreferrer" title={`${t("Open a ready email to")} ${who} ${t("in Gmail")}`}><GmailMark />Gmail</a>
      <a className="btn ghost sm" href={mailtoUrl(d.to, m.subject, body)} title={`${t("Open a ready email to")} ${who} ${t("in your mail app")}`}><Icon name="mail" size={13} />{t("Email")}</a>
    </span>);
}

interface DraftsProps { drafts: string[]; emails?: Record<string, string>; subject?: string; reference?: string }

export function ClarificationDrafts({ drafts, emails = {}, subject = "", reference = "" }: DraftsProps) {
  const { t, me, project } = useApp();
  const list: Draft[] = drafts.map((c) => { const i = c.indexOf(":"); const who = i > 0 ? c.slice(0, i).trim() : "";
    const text = (i > 0 ? c.slice(i + 1).trim() : c).replace(/^\w/, (ch) => ch.toUpperCase());
    return { who, text, to: emails[who] || "" }; });
  const { slice, pager } = usePaged(list, QUESTIONS_PAGE, "questions");
  if (!drafts.length) return null;
  const m: MailCtx = { subject: `${subject}${reference ? ` (${reference})` : ""}: ${t("clarification needed on your bid")}`, pkgLabel: subject, ref: reference,
    sender: me?.name || "", project: project?.name || "", all: list };
  return (
    <Panel icon="mail" tone="info" title={t("Questions to send to suppliers")} sub={t("Drafted from gaps in the bids. Gmail and Email open a complete, ready-to-send email to that supplier.")}
      extra={<span className="pill">{drafts.length}</span>} flush>
      <table className="x-table qd-table">
        <thead><tr><th>{t("Supplier")}</th><th>{t("Question")}</th><th className="num">{t("Send")}</th></tr></thead>
        <tbody>{slice.map((d) => (
          <tr key={`${d.who}-${d.text}`}>
            <td className="nowrap">{d.who ? <span className="pk2-who"><SupplierAvatar name={d.who} /><b>{d.who}</b></span> : <span className="na">{t("All suppliers")}</span>}
              <div className="small muted">{d.to || t("No email on file")}</div></td>
            <td>{d.text}</td>
            <td className="num nowrap"><DraftActions d={d} m={m} /></td>
          </tr>))}</tbody>
      </table>
      {list.length > QUESTIONS_PAGE && pager}
    </Panel>
  );
}

/** The answer hero's Award button lands here: bring the confirm button into view. */
function useScrollToConfirm() {
  useEffect(() => {
    if (location.hash !== "#confirm-award") return;
    const b = document.getElementById("confirm-award");
    b?.scrollIntoView({ block: "center" }); b?.focus();
  }, []);
}

/** The recommendation with the award controls. */
export function AwardCard({ lev, award, vendors, pkg, onDone, blocked = false, intro, decision }: LevelingProps & { intro?: ReactNode; decision?: ReactNode }) {
  const { t } = useApp();
  const a = useAward({ lev, award, vendors, onDone, blocked });
  useScrollToConfirm();
  const r = lev.result;
  if (!r.recommended) return (
    <AiCard agent="Bid leveling" label={t("Recommendation")} className="pk-rec none">
      {intro}
      <p><b>{t("No supplier can be recommended yet.")}</b> {t("The bids are not comparable until the open questions are answered.")}</p>
      {decision}
    </AiCard>);
  return <RecommendationCard rec={r.recommended} lev={lev} award={award} pkg={pkg} blocked={blocked} a={a} intro={intro} decision={decision} />;
}

/** The comparison of every bid on the same basis, then the questions to send. */
export function Leveling({ pkgId, lev, vendors, emails, subject, reference }: { pkgId: string; lev: LevelingEnvelope; vendors: VendorRow[]; emails?: Record<string, string>; subject?: string; reference?: string }) {
  return (
    <>
      <CompareBoard pkgId={pkgId} lev={lev} vendors={vendors} />
      <ClarificationDrafts drafts={lev.result.clarification_drafts} emails={emails} subject={subject} reference={reference} />
    </>
  );
}
