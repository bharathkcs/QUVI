"use client";
/** The leveled bid comparison for a package. `AwardCard` is the recommendation with the award controls (Overview tab);
 *  `Leveling` is the hidden-text notice, comparison table and drafted questions (Compare tab). */
import { ReactNode, useEffect, useState } from "react";
import { api, ApiError, beacon, errorText, inr } from "@/lib/api";
import { useApp } from "@/lib/app";
import { confidenceWord, docName, humanize } from "@/lib/humanize";
import type { HiddenText, LevelingEnvelope, PackageRow, PendingDecision, VendorRow } from "@/lib/models";
import { useAssistant } from "../assistant";
import { EvidenceView } from "../evidence";
import { Icon } from "../icons";
import { Chip, Panel, SourceCell, Tip, useOpenSource } from "../ui";
import { SupplierAvatar, TrustBadge } from "../packages/pkg-ui";

type LevResult = LevelingEnvelope["result"];
type LevVendor = LevResult["vendors"][number];
type Recommended = NonNullable<LevResult["recommended"]>;
const INPUTS_CHANGED = "The inputs changed after this recommendation. Approve the new inputs in the decision record first.";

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

function RecommendationFigures({ rec, vs, conf }: { rec: Recommended; vs: LevVendor[]; conf: { label: string; tone: string } }) {
  const { t } = useApp();
  const low = Math.min(...vs.map((v) => v.leveled_total ?? Infinity));
  const recVendor = vs.find((v) => v.vendor === rec.vendor);
  const savings = recVendor ? Math.max(...vs.map((v) => v.leveled_total || 0)) - (recVendor.leveled_total ?? 0) : 0;
  return (
    <div className="rec-figs">
      <div className="rf iris"><span>{t("True price")}<Tip text={t("The quoted price plus anything the supplier left out (freight, testing, spares), so every bid is compared on the same basis.")} />
        </span><b>{inr(recVendor?.leveled_total ?? low)}</b></div>
      <div className="rf green"><span>{t("Saving vs. highest bid")}</span><b>{savings > 0 ? inr(savings) : t("None")}</b></div>
      <div className="rf sky"><span>{t("Delivery")}</span><b>{recVendor?.delivery_weeks ? `${recVendor.delivery_weeks} ${t("weeks")}` : t("Not stated")}</b></div>
      <div className={`rf ${conf.tone === "ok" ? "teal" : conf.tone === "bad" ? "rose" : "amber"}`}><span>{t("Confidence")}<Tip text={t("How complete and consistent the bid documents were. Low confidence means check the figures before awarding.")} />
        </span><b>{t(conf.label)}</b></div>
    </div>
  );
}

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
    <div className="rec-ask"><span className="small muted"><Icon name="sparkles" size={13} /> {t("Ask AI about this recommendation")}</span>
      {qs.map((q) => <button key={q} className="as-chip" onClick={() => ask(q)}>{t(q)}</button>)}</div>);
}

interface RecProps { rec: Recommended; lev: LevelingEnvelope; award?: PendingDecision; pkg: PackageRow; blocked: boolean; a: AwardState }

function RecommendationCard({ rec, lev, award, pkg, blocked, a }: RecProps) {
  const { t } = useApp();
  const [choosing, setChoosing] = useState(false);
  const conf = confidenceWord(lev.confidence);
  const trustLabel = a.label[rec.vendor] || a.vs.find((v) => v.vendor === rec.vendor)?.trust_label || "";
  return (
    <section className="card rec pk-rec" aria-label={t("Recommendation")}>
      <div className="pk-rec-top">
        <SupplierAvatar name={rec.vendor} lg />
        <div className="u-min0 grow">
          <div className="overline"><Icon name="award" size={12} /> {t(pkg.awarded_vendor ? "Recommended (award made)" : "Recommended supplier")}</div>
          <h2 className="rec-name">{rec.vendor}</h2>
          {trustLabel && <TrustBadge label={trustLabel} />}
        </div>
      </div>
      <p className="rec-why">{rec.reason}.</p>
      {rec.narrative && <p className="rec-narr">{rec.narrative}</p>}
      <RecommendationFigures rec={rec} vs={a.vs} conf={conf} />
      {award ? (
        <div className="rec-actions">
          <button id="confirm-award" disabled={blocked} aria-describedby={blocked ? "stale-banner" : undefined} onClick={() => a.doAward(rec.vendor)}><Icon name="check" size={15} />{t("Confirm award to")} {rec.vendor}</button>
          <button className="ghost" type="button" aria-expanded={choosing} onClick={() => setChoosing(!choosing)}>{t("Choose a different supplier")}</button>
          <span className="small muted grow-r"><Icon name="lock" size={13} /> {t("Nothing is awarded until you confirm. Your name is recorded with the decision.")}</span>
        </div>) : null}
      {award && choosing && <ChooseOther rec={rec} a={a} blocked={blocked} />}
      {!award && pkg.awarded_vendor ? <div className="rec-done">
        <Icon name="checkCircle" size={18} />{t("Awarded to")} <b>{pkg.awarded_vendor}</b>{pkg.award_reason ? <span className="muted"> · {pkg.award_reason}</span> : null}</div> : null}
      <AskChips rec={rec} vs={a.vs} />
    </section>
  );
}

function HiddenTextNotice({ items }: { items: HiddenText[] }) {
  const { t, drawer, project } = useApp();
  const show = (s: HiddenText) => drawer(`${docName(s.document || s.filename)} · ${t("page")} ${s.page}`,
    <EvidenceView projectId={project?.id ?? ""} target={{ filename: s.document || s.filename, page: s.page || 1, bbox: s.bbox || null,
      lineStart: s.line ?? null, tone: "bad", label: t("Hidden text, ignored"), quote: s.text }} />);
  if (!items.length) return null;
  return (
    <div className="notice safe" role="note"><Icon name="shield" size={18} />
      <div>
        <b>{t("Safety check passed")}</b> {t("Hidden text aimed at the AI was found in")} {items.map((s) =>
          `${docName(s.document)} (${t("page")} ${s.page})`).join(", ")}. {t("It was ignored and did not affect this comparison.")}
        <details><summary>{t("Show the text that was ignored")}</summary>{items.map((s, i) => <div key={i} className="row u-gap-8"><q>{s.text}</q>
          <button type="button" className="ghost sm" onClick={() => show(s)}><Icon name="eye" size={13} />{t("Show on the page")}</button></div>)}</details></div></div>
  );
}

function NumCell({ children, sid, onOpen }: { children: ReactNode; sid?: string | null; onOpen: (sid: string) => void }) {
  const { t } = useApp();
  return <SourceCell sid={sid} className="num" title={t("See where this comes from")} onOpen={() => sid && onOpen(sid)}>{children}</SourceCell>;
}

const CONDITION_ROWS = ["validity", "warranty", "payment_terms", "price_escalation", "taxes"];

interface TableProps { lev: LevelingEnvelope; vs: LevVendor[]; label: Record<string, string> }

function VendorHead({ v, rec, label }: { v: LevVendor; rec: boolean; label: string }) {
  const { t } = useApp();
  return (
    <th className={`num ${rec ? "rec-col" : ""}`} scope="col">
      <span className="cmp-vh"><SupplierAvatar name={v.vendor} /><span className="cmp-vn">{v.vendor}</span></span>
      <span className="cmp-vt">{rec && <span className="chip accent nodot"><Icon name="award" size={11} />{t("Recommended")}</span>}{label && <TrustBadge label={label} />}</span>
    </th>);
}

function ComparisonTable({ lev, vs, label }: TableProps) {
  const { t } = useApp();
  const open = useOpenSource();
  const src = Object.fromEntries(lev.sources.map((s) => [s.id, s]));
  const onOpen = (sid: string) => open(src[sid]);
  const rec = lev.result.recommended;
  const low = Math.min(...vs.map((v) => v.leveled_total ?? Infinity));
  const scopes: string[] = Array.from(new Set(vs.flatMap((v) => v.adders.map((a) => a.scope))));
  const na = (txt: string) => <span className="na">{t(txt)}</span>;
  return (
    <div className="tablewrap" tabIndex={0}><table className="dt compare"><thead><tr><th className="u-w-220" scope="col">{t("Line")}</th>{vs.map((v) => (
      <VendorHead key={v.vendor} v={v} rec={rec?.vendor === v.vendor} label={label[v.vendor] || v.trust_label || ""} />))}</tr></thead><tbody>
      <tr><td>{t("Quoted price")}</td>{vs.map((v) => <NumCell key={v.vendor} sid={v.quoted_source_id} onOpen={onOpen}>{v.quoted_total == null ? na("Not quoted") : inr(v.quoted_total)}</NumCell>)}</tr>
      {scopes.map((sc) => <tr key={sc}><td><span className="add">+</span> {sc} <span className="muted small">{t("(left out, added)")}</span>
        </td>{vs.map((v) => { const a = v.adders.find((x) => x.scope === sc);
        return a ? <NumCell key={v.vendor} sid={a.source_ids[0]} onOpen={onOpen}>{a.amount == null ? na("Not priced by supplier") : inr(a.amount)}<div className="small muted">{humanize(a.basis)}</div>
          </NumCell> : <NumCell key={v.vendor} onOpen={onOpen}><span className="incl"><Icon name="check" size={12} />{t("Included")}</span></NumCell>; })}</tr>)}
      <tr className="total"><td>{t("True price")} <Tip text={t("Quoted price plus everything the supplier left out.")} />
        </td>{vs.map((v) => <td key={v.vendor} className={`num ${v.leveled_total === low ? "tone-ok" : ""}`}>
        {v.leveled_total === low && <span className="chip ok u-mr-8">{t("Lowest")}</span>}{v.leveled_total == null ? na("Not comparable yet") : inr(v.leveled_total)}</td>)}</tr>
      <tr><td>{t("Delivery time")}</td>{vs.map((v) => <NumCell key={v.vendor} onOpen={onOpen}>{v.delivery_weeks ? `${v.delivery_weeks} ${t("weeks")}` : na("Not stated")}</NumCell>)}</tr>
      {CONDITION_ROWS.map((cat) => <tr key={cat}>
        <td>{humanize(cat)}</td>{vs.map((v) => { const c = v.conditions.find((x) => x.category === cat);
        return c ? <NumCell key={v.vendor} sid={c.source_ids[0]} onOpen={onOpen}>{c.text}</NumCell> : <NumCell key={v.vendor} onOpen={onOpen}>{na("Not stated by supplier")}</NumCell>; })}</tr>)}
    </tbody></table></div>
  );
}

export function ClarificationDrafts({ drafts }: { drafts: string[] }) {
  const { t, toast } = useApp();
  if (!drafts.length) return null;
  return (
    <Panel icon="mail" tone="info" title={t("Questions to send to suppliers")} sub={t("Drafted from gaps in the bids. Copy and send, or add them under Questions.")}
      extra={<span className="pill">{drafts.length}</span>}>
      <ul className="pk-drafts">{drafts.map((c: string) => { const i = c.indexOf(":"); const who = i > 0 ? c.slice(0, i) : ""; return (
        <li key={c}>{who ? <SupplierAvatar name={who} /> : <span className="ptile info"><Icon name="mail" size={14} /></span>}
          <span className="grow">{who && <b>{who}</b>}<span>{i > 0 ? c.slice(i + 1).trim() : c}</span></span>
          <button className="ghost sm" aria-label={`${t("Copy")}: ${c}`} onClick={() => { navigator.clipboard?.writeText(c); toast(t("Copied."), "ok"); }}>
            <Icon name="copy" size={13} />{t("Copy")}</button></li>); })}</ul>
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
export function AwardCard({ lev, award, vendors, pkg, onDone, blocked = false }: LevelingProps) {
  const { t } = useApp();
  const a = useAward({ lev, award, vendors, onDone, blocked });
  useScrollToConfirm();
  const r = lev.result;
  if (!r.recommended) return (
    <section className="card pk-rec none" aria-label={t("Recommendation")}><div className="row u-gap-12"><span className="ptile warn"><Icon name="alert" size={18} /></span>
      <div><b>{t("No supplier can be recommended yet.")}</b><div className="small muted">{t("The bids are not comparable until the open questions are answered.")}</div></div></div></section>);
  return <RecommendationCard rec={r.recommended} lev={lev} award={award} pkg={pkg} blocked={blocked} a={a} />;
}

/** The comparison of every bid on the same basis. */
export function Leveling({ lev, vendors }: { lev: LevelingEnvelope; vendors: VendorRow[] }) {
  const { t } = useApp();
  const conf = confidenceWord(lev.confidence);
  const r = lev.result;
  const vs = r.vendors.filter((v) => v.quoted_total != null);
  const label = Object.fromEntries(vendors.map((v) => [v.name, v.label]));
  return (
    <>
      <HiddenTextNotice items={r.suspicious_content} />
      <Panel icon="scale" title={t("Leveled comparison")} sub={t("Every bid on the same basis. Select any figure to see the exact line in the supplier's document.")} flush
        extra={<Chip label={`${t("Confidence")}: ${t(conf.label)}`} cls={conf.tone} />}>
        <ComparisonTable lev={lev} vs={vs} label={label} />
      </Panel>
      <ClarificationDrafts drafts={r.clarification_drafts} />
    </>
  );
}
