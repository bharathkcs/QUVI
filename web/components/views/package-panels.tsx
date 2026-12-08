"use client";
/** Panels of the package page: supplier checks (drawer), bids received as supplier cards, and supplier invitations. */
import { Fragment, useEffect, useRef, useState } from "react";
import { api, errorText, inr } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import { humanize } from "@/lib/humanize";
import { useJob } from "@/lib/jobs";
import { JobBar } from "../job-bar";
import { BulkBids, RevisedBid } from "../packages/bid-upload";
import { ScorecardTable } from "../packages/scorecard";
import { CopyButton, InviteForm } from "../packages/invite-form";
import { Icon, IconName } from "../icons";
import { Empty, Panel, Skeleton, useFmtDate } from "../ui";
import { SupplierAvatar, TrustBadge } from "../packages/pkg-ui";
import { Badge, Section } from "../x";
import type { BidRow, BidsResponse, LevelingEnvelope, LevVendor, PackageRow, VendorDetail, VendorRow } from "@/lib/models";

const PCT = 100;

export type Call = (fn: () => Promise<unknown>, msg?: string) => Promise<void>;

const CHECK_LOOK: Record<string, [string, string, IconName]> = { pass: ["Passed", "ok", "checkCircle"], fail: ["Failed", "bad", "xCircle"] };

const RING_R = 22;

type Check = VendorDetail["checks"][number];

function checksWord(checks: Check[], coreOk: boolean, t: (k: string) => string): [string, string] {
  const failed = checks.filter((c) => c.result === "fail").length;
  const passed = checks.filter((c) => c.result === "pass").length;
  if (failed) return [`${failed} ${t(failed === 1 ? "check failed" : "checks failed")}`, "bad"];
  if (coreOk || passed === checks.length) return [`${t("All core checks passed")} · ${passed} ${t("of")} ${checks.length}`, "ok"];
  return [`${passed} ${t("of")} ${checks.length} ${t("checks passed")}`, "warn"];
}

/** One line ("All core checks passed") that opens the individual checks on hover, focus or click, instead of a wall of
 *  badges. Closes on Escape or a click outside. */
function ChecksPopover({ checks, coreOk }: { checks: Check[]; coreOk: boolean }) {
  const { t } = useApp();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (box.current && !box.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", away); document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", away); document.removeEventListener("keydown", esc); };
  }, [open]);
  if (!checks.length) return null;
  const [word, tone] = checksWord(checks, coreOk, t);
  return (
    <div className={`ck-pop ${open ? "open" : ""}`} ref={box}>
      <button type="button" className={`ck-btn tone-${tone}`} aria-expanded={open} onClick={() => setOpen(!open)}>
        <Icon name={tone === "ok" ? "checkCircle" : tone === "bad" ? "xCircle" : "info"} size={14} />{word}<Icon name="chevronDown" size={13} /></button>
      <ul className="ck-list" aria-label={t("Checks")}>{checks.map((ch) => { const [label, tn, icon] = CHECK_LOOK[ch.result] || [humanize(ch.result), "grey", "help"]; return (
        <li key={ch.type} className={`tone-${tn}`}><Icon name={icon as IconName} size={13} />
          <span className="u-min0"><b>{humanize(ch.type)}</b> · {t(label)}{ch.evidence && <span className="ck-ev">{ch.evidence}</span>}
            <small>{t("Source")}: {ch.source_name || t("Not checked yet")}</small></span></li>); })}</ul>
    </div>);
}

/** A supplier's checks as a scorecard: a ring with the share of checks done, the reasons, then one tile per check. */
export function VendorDrawer({ vid }: { vid: string }) {
  const { t } = useApp();
  const [v] = useLoad(() => api<VendorDetail>(`/vendors/${vid}`), [vid]);
  if (!v) return <Skeleton rows={2} height={90} />;
  const a = v.assessment?.result || {};
  const pct = a.checks_completed_pct ?? 0;
  const passed = v.checks.filter((c) => c.result === "pass").length;
  const failed = v.checks.filter((c) => c.result === "fail").length;
  const c = 2 * Math.PI * RING_R;
  const why = (a.reasons ?? []).filter((r) => !/all core checks passed/i.test(r.text));   // the checks button already says so
  return (
    <div className="pk-vd vd2">
      <div className="vd2-sum">
        <div className="vd2-ring" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} aria-label={t("Checks completed")}>
          <svg viewBox="0 0 52 52" aria-hidden="true"><circle cx="26" cy="26" r={RING_R} className="bg" /><circle cx="26" cy="26" r={RING_R} className="fg" strokeDasharray={`${(c * pct) / PCT} ${c}`} /></svg>
          <b>{pct}%</b></div>
        <div className="u-min0"><TrustBadge label={v.label} /><p className="small">{t("of checks completed")} · <b>{passed}</b> {t("passed")}{failed ? <> · <b className="tone-bad">{failed}</b> {t("failed")}</> : null}</p></div>
      </div>
      {why.length > 0 && <ul className="vd2-why">{why.map((r) => <li key={r.code} className={r.severity === "hard" ? "bad" : "warn"}>
        <Icon name={r.severity === "hard" ? "xCircle" : "info"} size={14} /><span>{r.text}</span></li>)}</ul>}
      <ChecksPopover checks={v.checks} coreOk={why.length < (a.reasons ?? []).length} />
      {a.scorecard && <ScorecardTable card={a.scorecard} />}
      {(a.next_steps || []).length > 0 && <><h3>{t("Suggested next steps")}</h3>{(a.next_steps ?? []).map((s) => <details key={s.text} className="card">
        <summary>{s.text}</summary><b>{s.email_draft.subject}</b><pre className="small u-prewrap">{s.email_draft.body}</pre></details>)}</>}
    </div>);
}

/** Kept for other pages that list supplier checks as a table. */
export function VendorsPanel({ vendors }: { vendors: VendorRow[] }) {
  const { t, drawer } = useApp();
  return (
    <Panel icon="shield" tone="info" title={t("Supplier checks")} sub={t("Registration, tax and track record")} flush extra={<span className="pill">{vendors.length}</span>}>
      {vendors.length ? <ul className="pk-sups pad">{vendors.map((v) => <li key={v.name}><SupplierAvatar name={v.name} /><b className="grow">{v.name}</b><TrustBadge label={v.label} />
        {v.id && <button className="ghost sm" data-vendor={v.id} onClick={() => drawer(v.name, <VendorDrawer vid={v.id ?? ""} />)}>{t("View checks")}</button>}</li>)}</ul>
        : <Empty icon="shield" tone="grey" title={t("Supplier checks run when bids close.")} />}
    </Panel>
  );
}

interface BidRowProps { b: BidRow; v?: VendorRow; lev: LevelingEnvelope | null; low: number; open: boolean; toggle: () => void; revise?: React.ReactNode }


function BidDetail({ lv, v }: { lv?: LevVendor; v: VendorRow }) {
  const { t } = useApp();
  return (
    <div className="pk2-detail pk2-detail-2">
      <section className="pk2-sec"><h3>{t("Conditions in this bid")}</h3>
        {lv && lv.conditions.length ? <ul className="pk2-next">{lv.conditions.map((c) => <li key={c.text} className="info"><Icon name="file" size={14} /><span>{c.text}</span></li>)}</ul>
          : <p className="na">{t("No special conditions stated.")}</p>}
        {lv && lv.adders.length > 0 && <><h3>{t("Left out of the price, added to compare")}</h3>
          <ul className="pk2-next">{lv.adders.map((a) => <li key={a.scope} className="warn"><Icon name="plus" size={14} /><span>{a.scope}: {a.amount == null ? t("not priced") : inr(a.amount)}</span></li>)}</ul></>}
      </section>
      <section className="pk2-sec"><h3>{t("Supplier checks")}</h3>{v.id ? <VendorDrawer vid={v.id} /> : <p className="na">{t("Not checked yet")}</p>}</section>
    </div>);
}

function BidLine({ b, v, lev, low, open, toggle, revise }: BidRowProps) {
  const { t } = useApp();
  const fmt = useFmtDate();
  const lv = lev?.result.vendors.find((x) => x.vendor === b.vendor);
  const rec = lev?.result.recommended?.vendor === b.vendor;
  const na = (s: string) => <span className="na">{t(s)}</span>;
  const diff = lv?.leveled_total != null && isFinite(low) && low > 0 ? Math.round(((lv.leveled_total - low) / low) * PCT) : null;
  return (
    <Fragment>
      <tr className={`pk2-click ${open ? "open" : ""} ${rec ? "rec" : ""}`} onClick={v ? toggle : undefined}>
        <td><span className="pk2-who"><SupplierAvatar name={b.vendor} /><b>{b.vendor}</b></span></td>
        <td>{rec ? <Badge tone="ok">{t("Recommended")}</Badge> : b.late ? <Badge tone="crit">{t("Late")}</Badge> : <Badge tone="neutral">{t(humanize(b.status))}</Badge>}</td>
        <td>{v ? <TrustBadge label={v.label} /> : na("Not checked yet")}</td>
        <td className="num tnum">{lv ? inr(lv.quoted_total) : na("Sealed")}</td>
        <td className="num tnum">{lv?.leveled_total != null ? <><b>{inr(lv.leveled_total)}</b>
          <span className={`pk2-sub ${diff ? "" : "tone-ok"}`}>{diff ? `+${diff}% ${t("vs lowest")}` : t("Lowest")}</span></> : na(lv ? "Not comparable yet" : "After opening")}</td>
        <td className="nowrap">{lv?.delivery_weeks ? `${lv.delivery_weeks} ${t("weeks")}` : na("Not stated")}</td>
        <td className="nowrap">{fmt(b.received_at)}</td>
        <td className="exp"><span className="row nowrap u-gap-6">{revise}{v && <button type="button" className="ghost sm icon-only" data-vendor={v.id} aria-expanded={open} aria-label={`${t(open ? "Hide details" : "Show details")}: ${b.vendor}`} onClick={(e) => { e.stopPropagation(); toggle(); }}>
          <Icon name={open ? "chevronUp" : "chevronDown"} size={15} /></button>}</span></td>
      </tr>
      {open && v && <tr className="detail-row"><td colSpan={8}><BidDetail lv={lv} v={v} /></td></tr>}
    </Fragment>);
}

interface BidsProps { id: string; p: PackageRow; bids: BidsResponse; vendors: VendorRow[]; lev: LevelingEnvelope | null; call: Call }

const OPENED = ["closed", "awaiting_award", "awarded"];

/** A bid that came by email or by hand: the analyst adds it with the supplier's name. Once bids are open, the comparison re-runs. */
function AddBidForm({ id, opened, call }: { id: string; opened: boolean; call: Call }) {
  const { t, toast } = useApp();
  const job = useJob();
  const submit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget; const f = new FormData(form);
    const name = String(f.get("vendor_name") || "").trim(); const file = f.get("file");
    if (!name || !(file instanceof File) || !file.size) { toast(t("Enter the supplier's name and choose their bid file."), "bad"); return; }
    await call(async () => {
      await job.run(`/packages/${id}/bids/upload`, { body: f });
      if (opened) await job.run(`/packages/${id}/leveling/run`).catch(() => undefined);
      form.reset();
    }, opened ? "Bid added. The comparison was updated." : "Bid added and sealed. Open the bids when you have them all.");
  };
  return (
    <Panel icon="upload" tone="info" title={t("Add a bid you received")} sub={t("Got a quote by email or on paper? Add it here, one supplier at a time (PDF or Excel).")}>
      <form className="iv-form addbid" onSubmit={submit}>
        <div className="grid g2 u-gap-12"><label>{t("Supplier name")}<input name="vendor_name" required maxLength={120} placeholder="Cummins Sales & Service" /></label>
          <label>{t("Bid file (PDF or Excel)")}<input name="file" type="file" accept=".pdf,.xlsx" required /></label></div>
        <div><button disabled={!!job.step}><Icon name="upload" size={14} />{job.step ? t("Reading the bid…") : t("Add bid")}</button></div>
        <JobBar step={job.step} />
      </form>
    </Panel>);
}

export function BidsPanel({ id, p, bids, vendors, lev, call }: BidsProps) {
  const { t, promptText } = useApp();
  const [open, setOpen] = useState<string | null>(null);
  const vBy = Object.fromEntries(vendors.map((v) => [v.name, v]));
  const low = Math.min(...(lev?.result.vendors || []).map((v) => v.leveled_total ?? Infinity));
  const job = useJob();
  const openEarly = async () => {
    const reason = await promptText({ title: t("Open bids before the deadline?"), body: t("This is logged with your name and shown to reviewers."),
      label: t("Reason"), minLength: 5, confirmLabel: t("Open early"), danger: true });
    if (!reason) return;
    call(() => job.run(`/packages/${id}/open-early`, { body: { reason } }), "Bids opened and compared.");
  };
  return (
    <div className="x-stack">
      <JobBar step={job.step} />
      <Section title={t("Bids received")} total={bids.bids.length}
        extra={!OPENED.includes(p.status) && bids.bids.length > 0 ? <button className="ghost sm" id="early" disabled={!!job.step} onClick={openEarly}><Icon name="lock" size={13} />{t(p.status === "open" ? "Open early" : "Open bids and compare")}</button> : undefined}>
        {bids.bids.length ? <table className="x-table pk2-bidtab">
          <thead><tr><th>{t("Supplier")}</th><th>{t("Status")}</th><th>{t("Supplier checks")}</th><th className="num">{t("Quoted")}</th><th className="num">{t("True price")}</th>
            <th>{t("Delivery")}</th><th>{t("Received")}</th><th className="exp"><span className="sr-only">{t("Details")}</span></th></tr></thead>
          <tbody>{bids.bids.map((b) => <BidLine key={b.id} b={b} v={vBy[b.vendor]} lev={lev} low={low} open={open === b.id} toggle={() => setOpen(open === b.id ? null : b.id)}
            revise={p.status !== "awarded" ? <RevisedBid pkgId={id} vendor={b.vendor} opened={OPENED.includes(p.status)} call={call} /> : undefined} />)}</tbody>
        </table> : <Empty icon="mail" tone="grey" title={t("No bids yet.")}
          hint={`${t("Bids arrive three ways: add one you received (below, one or many), send suppliers a private bid link (Invitations), or let your connected mailbox file emails whose subject carries")} ${p.rfq_ref || `RFQ-${p.code}`}.`} />}
      </Section>
      {p.status !== "awarded" && <div className="grid g2 u-gap-12 pk-addbids"><AddBidForm id={id} opened={OPENED.includes(p.status)} call={call} />
        <BulkBids pkgId={id} opened={OPENED.includes(p.status)} call={call} /></div>}
    </div>
  );
}

const INVITE_STEPS = ["Invited", "Opened", "Submitted"];

function InviteProgress({ status }: { status: string }) {
  const { t } = useApp();
  const at = status === "submitted" ? 2 : status === "opened" ? 1 : 0;
  return (
    <ol className="iv-steps" aria-label={`${t("Progress")}: ${t(INVITE_STEPS[at])}`}>
      {INVITE_STEPS.map((s, i) => <li key={s} className={i <= at ? "done" : ""}><span className="iv-dot" aria-hidden="true" />{t(s)}</li>)}
    </ol>);
}

function InvitedPanel({ bids, call }: { bids: BidsResponse; call: Call }) {
  const { t } = useApp();
  const fmt = useFmtDate();
  const sub = bids.tracker.filter((x) => x.status === "submitted").length;
  const pct = bids.tracker.length ? Math.round((sub / bids.tracker.length) * PCT) : 0;
  const when = (v?: string | null) => (v ? fmt(v) : <span className="na">{t("Not yet")}</span>);
  return (
    <Section title={t("Invited suppliers")} total={bids.tracker.length}
      extra={bids.tracker.length ? <span className="iv-prog"><span className="iv-bar" aria-hidden="true"><span style={{ width: `${pct}%` }} /></span>
        <span className="small">{sub} {t("of")} {bids.tracker.length} {t("have submitted a bid")}</span></span> : undefined}>
      {bids.tracker.length ? <table className="x-table">
        <thead><tr><th>{t("Supplier")}</th><th>{t("Progress")}</th><th>{t("Opened the link")}</th><th>{t("Bid submitted")}</th><th className="num"><span className="sr-only">{t("Actions")}</span></th></tr></thead>
        <tbody>{bids.tracker.map((x) => <tr key={x.id}>
          <td><span className="pk2-who"><SupplierAvatar name={x.vendor} /><span className="u-min0"><b>{x.vendor}</b><span className="pk2-sub">{x.email}</span></span></span></td>
          <td><InviteProgress status={x.status} /></td>
          <td className="nowrap">{when(x.opened_at)}</td><td className="nowrap">{when(x.submitted_at)}</td>
          <td className="num nowrap">{["invited", "opened"].includes(x.status) && <NewLink inviteId={x.id} />}{["invited", "opened"].includes(x.status) && <button className="ghost sm" onClick={() => call(() => api(`/invites/${x.id}/remind`, { method: "POST" }), "Reminder sent.")}>
            <Icon name="bell" size={13} />{t("Remind")}</button>}</td></tr>)}</tbody>
      </table> : <Empty icon="users" tone="grey" title={t("No suppliers invited through a bid link yet.")} hint={t("Invite suppliers with a secure bid link. Bids uploaded by you still count.")} />}
    </Section>
  );
}

function NewLink({ inviteId }: { inviteId: string }) {
  const { t, toast } = useApp();
  const [link, setLink] = useState("");
  const make = async () => {
    try { setLink((await api<{ link: string }>(`/invites/${inviteId}/link`, { method: "POST" })).link); }
    catch (er) { toast(errorText(er), "bad"); }
  };
  if (link) return <span className="ivx-newlink"><input readOnly value={link} aria-label={t("New bid link")} onFocus={(e) => e.target.select()} /><CopyButton text={link} /></span>;
  return <button className="ghost sm" title={t("Makes a fresh private link. The old link stops working.")} onClick={make}><Icon name="link" size={13} />{t("Get link")}</button>;
}

export function InvitePanels({ id, p, bids, call }: { id: string; p: PackageRow; bids: BidsResponse; call: Call }) {
  const form = <InviteForm id={id} p={p} call={call} />;
  const list = <InvitedPanel bids={bids} call={call} />;
  return <div className="x-stack">{bids.tracker.length ? <>{list}{form}</> : <>{form}{list}</>}</div>;
}
