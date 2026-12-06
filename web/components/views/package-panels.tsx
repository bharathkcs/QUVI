"use client";
/** Panels of the package page: supplier checks (drawer), bids received as supplier cards, and supplier invitations. */
import { Fragment, useState } from "react";
import { api, errorText, inr } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import { humanize } from "@/lib/humanize";
import { Icon, IconName } from "../icons";
import { Empty, Panel, Skeleton, useFmtDate } from "../ui";
import { SupplierAvatar, TrustBadge } from "../packages/pkg-ui";
import { Badge, Section } from "../x";
import type { BidRow, BidsResponse, InvitePreview, LevelingEnvelope, LevVendor, PackageRow, VendorDetail, VendorRow } from "@/lib/models";

const PCT = 100;

export type Call = (fn: () => Promise<unknown>, msg?: string) => Promise<void>;

const CHECK_LOOK: Record<string, [string, string, IconName]> = { pass: ["Passed", "ok", "checkCircle"], fail: ["Failed", "bad", "xCircle"] };

const RING_R = 22;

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
  return (
    <div className="pk-vd vd2">
      <div className="vd2-sum">
        <div className="vd2-ring" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} aria-label={t("Checks completed")}>
          <svg viewBox="0 0 52 52" aria-hidden="true"><circle cx="26" cy="26" r={RING_R} className="bg" /><circle cx="26" cy="26" r={RING_R} className="fg" strokeDasharray={`${(c * pct) / PCT} ${c}`} /></svg>
          <b>{pct}%</b></div>
        <div className="u-min0"><TrustBadge label={v.label} /><p className="small">{t("of checks completed")} · <b>{passed}</b> {t("passed")}{failed ? <> · <b className="tone-bad">{failed}</b> {t("failed")}</> : null} · {t("point at a badge for the details")}</p></div>
      </div>
      {(a.reasons || []).length > 0 && <ul className="vd2-why">{(a.reasons ?? []).map((r) => <li key={r.code} className={r.severity === "hard" ? "bad" : "warn"}>
        <Icon name={r.severity === "hard" ? "xCircle" : "info"} size={14} /><span>{r.text}</span></li>)}</ul>}
      <ul className="vd2-badges" aria-label={t("Checks")}>{v.checks.map((ch) => { const [label, tone, icon] = CHECK_LOOK[ch.result] || [humanize(ch.result), "grey", "help"]; return (
        <li key={ch.type} className={`tone-${tone}`} tabIndex={0}>
          <Icon name={icon as IconName} size={13} /><span>{humanize(ch.type)}</span>
          <span className="vd2-tip" role="tooltip"><b>{t(label)}</b>{ch.evidence && <span>{ch.evidence}</span>}<small>{t("Source")}: {ch.source_name || t("Not checked yet")}</small></span></li>); })}</ul>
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

interface BidRowProps { b: BidRow; v?: VendorRow; lev: LevelingEnvelope | null; low: number; open: boolean; toggle: () => void }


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

function BidLine({ b, v, lev, low, open, toggle }: BidRowProps) {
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
        <td className="exp">{v && <button type="button" className="ghost sm icon-only" data-vendor={v.id} aria-expanded={open} aria-label={`${t(open ? "Hide details" : "Show details")}: ${b.vendor}`} onClick={(e) => { e.stopPropagation(); toggle(); }}>
          <Icon name={open ? "chevronUp" : "chevronDown"} size={15} /></button>}</td>
      </tr>
      {open && v && <tr className="detail-row"><td colSpan={8}><BidDetail lv={lv} v={v} /></td></tr>}
    </Fragment>);
}

interface BidsProps { id: string; p: PackageRow; bids: BidsResponse; vendors: VendorRow[]; lev: LevelingEnvelope | null; call: Call }

/** Where the bidding stands: who has bid (a ring and every supplier with its state), and the spread of true prices and
 *  delivery times from best to worst, so the range is visible at a glance. */
function BidKpis({ bids, lev }: { bids: BidsResponse; lev: LevelingEnvelope | null }) {
  const { t } = useApp();
  const invited = Math.max(bids.tracker.length, bids.bids.length);
  const got = bids.bids.length;
  const vs = (lev?.result.vendors || []).filter((v) => v.leveled_total != null).sort((x, y) => (x.leveled_total ?? 0) - (y.leveled_total ?? 0));
  const ws = (lev?.result.vendors || []).filter((v) => v.delivery_weeks).sort((x, y) => (x.delivery_weeks ?? 0) - (y.delivery_weeks ?? 0));
  const c = 2 * Math.PI * RING_R;
  const people = bids.tracker.length ? bids.tracker.map((x) => ({ name: x.vendor, done: x.status === "submitted", late: bids.bids.some((b) => b.vendor === x.vendor && b.late) }))
    : bids.bids.map((b) => ({ name: b.vendor, done: true, late: !!b.late }));
  return (
    <section className="x-card bk" aria-label={t("Where the bidding stands")}>
      <div className="bk-who">
        <div className="vd2-ring bk-ring" role="img" aria-label={`${got} ${t("of")} ${invited} ${t("bids received")}`}>
          <svg viewBox="0 0 52 52" aria-hidden="true"><circle cx="26" cy="26" r={RING_R} className="bg" /><circle cx="26" cy="26" r={RING_R} className="fg" strokeDasharray={`${invited ? (c * got) / invited : 0} ${c}`} /></svg>
          <b>{got}<small>/{invited}</small></b></div>
        <div className="u-min0"><h3>{t("Bids received")}</h3>
          <p className="small muted">{bids.not_yet_submitted.length ? `${bids.not_yet_submitted.length} ${t("still awaited")}` : t("Every invited supplier has bid")}</p>
          <ul className="bk-people">{people.map((x) => <li key={x.name} className={x.done ? "done" : "wait"} title={x.name}><SupplierAvatar name={x.name} />
            <span className="u-min0">{x.name}</span><Icon name={x.done ? "checkCircle" : "clock"} size={13} />{x.late && <span className="chip bad nodot">{t("Late")}</span>}</li>)}</ul></div>
      </div>
      <SpreadBar icon="wallet" hue="teal" title={t("True price range")} lo={vs[0] && [vs[0].vendor, inr(vs[0].leveled_total)]} hi={vs.length > 1 ? [vs[vs.length - 1].vendor, inr(vs[vs.length - 1].leveled_total)] : undefined}
        gap={vs.length > 1 && vs[0].leveled_total ? `${((((vs[vs.length - 1].leveled_total ?? 0) - (vs[0].leveled_total ?? 0)) / vs[0].leveled_total) * PCT).toFixed(1)}% ${t("between cheapest and dearest")}` : t("shown once bids are opened")} />
      <SpreadBar icon="truck" hue="sky" title={t("Delivery time range")} lo={ws[0] && [ws[0].vendor, `${ws[0].delivery_weeks} ${t("weeks")}`]}
        hi={ws.length > 1 ? [ws[ws.length - 1].vendor, `${ws[ws.length - 1].delivery_weeks} ${t("weeks")}`] : undefined}
        gap={ws.length > 1 ? `${(ws[ws.length - 1].delivery_weeks ?? 0) - (ws[0].delivery_weeks ?? 0)} ${t("weeks between fastest and slowest")}` : t("shown once bids are opened")} />
    </section>);
}

function SpreadBar({ icon, hue, title, lo, hi, gap }: { icon: IconName; hue: string; title: string; lo?: [string, string]; hi?: [string, string]; gap: string }) {
  const { t } = useApp();
  return (
    <div className={`bk-spread hue-${hue}`}>
      <h3><span className="bk-ic"><Icon name={icon} size={15} /></span>{title}</h3>
      {lo ? <>
        <div className="bk-ends"><span><small>{t("Best")}</small><b>{lo[1]}</b><span className="u-min0">{lo[0]}</span></span>
          {hi && <span className="r"><small>{t("Highest")}</small><b>{hi[1]}</b><span className="u-min0">{hi[0]}</span></span>}</div>
        <span className="bk-track" aria-hidden="true"><i className="a" /><i className="b" /></span>
        <p className="small muted">{gap}</p></> : <p className="na">{gap}</p>}
    </div>);
}

export function BidsPanel({ id, p, bids, vendors, lev, call }: BidsProps) {
  const { t, promptText } = useApp();
  const [open, setOpen] = useState<string | null>(null);
  const vBy = Object.fromEntries(vendors.map((v) => [v.name, v]));
  const low = Math.min(...(lev?.result.vendors || []).map((v) => v.leveled_total ?? Infinity));
  const openEarly = async () => {
    const reason = await promptText({ title: t("Open bids before the deadline?"), body: t("This is logged with your name and shown to reviewers."),
      label: t("Reason"), minLength: 5, confirmLabel: t("Open early"), danger: true });
    if (reason) call(() => api(`/packages/${id}/open-early`, { method: "POST", body: { reason } }), "Bids opened.");
  };
  return (
    <div className="x-stack">
      <BidKpis bids={bids} lev={lev} />
      <Section title={t("Bids received")} total={bids.bids.length}
        extra={p.status === "open" ? <button className="ghost sm" id="early" onClick={openEarly}><Icon name="lock" size={13} />{t("Open early")}</button> : undefined}>
        {bids.bids.length ? <table className="x-table pk2-bidtab">
          <thead><tr><th>{t("Supplier")}</th><th>{t("Status")}</th><th>{t("Supplier checks")}</th><th className="num">{t("Quoted")}</th><th className="num">{t("True price")}</th>
            <th>{t("Delivery")}</th><th>{t("Received")}</th><th className="exp"><span className="sr-only">{t("Details")}</span></th></tr></thead>
          <tbody>{bids.bids.map((b) => <BidLine key={b.id} b={b} v={vBy[b.vendor]} lev={lev} low={low} open={open === b.id} toggle={() => setOpen(open === b.id ? null : b.id)} />)}</tbody>
        </table> : <Empty icon="mail" tone="grey" title={t("No bids yet.")} hint={t("Bids appear here the moment a supplier submits through their link.")} />}
      </Section>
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
          <td className="num">{["invited", "opened"].includes(x.status) && <button className="ghost sm" onClick={() => call(() => api(`/invites/${x.id}/remind`, { method: "POST" }), "Reminder sent.")}>
            <Icon name="bell" size={13} />{t("Remind")}</button>}</td></tr>)}</tbody>
      </table> : <Empty icon="users" tone="grey" title={t("No suppliers invited through a bid link yet.")} hint={t("Invite suppliers with a secure bid link. Bids uploaded by you still count.")} />}
    </Section>
  );
}

function InviteForm({ id, call }: { id: string; call: Call }) {
  const { t, toast } = useApp();
  const [preview, setPreview] = useState<InvitePreview[] | null>(null);
  const makePreview = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault(); const f = new FormData(e.currentTarget);
    const vendors = String(f.get("vendors")).split("\n").map((l) => l.split(",").map((x) => x.trim())).filter((x) => x[0] && x[1]).map(([name, email]) => ({ name, email }));
    if (!vendors.length) { toast(t("Add at least one supplier as: Name, email"), "bad"); return; }
    try { setPreview(await api<InvitePreview[]>(`/packages/${id}/invites`, { method: "POST", body: { vendors,
      deadline: new Date(String(f.get("deadline"))).toISOString(), grace_hours: +String(f.get("grace")) } })); } catch (er) { toast(errorText(er), "bad"); }
  };
  const send = () => call(async () => { const r = await api<{ sent: unknown[] }>(`/packages/${id}/invites/send`, { method: "POST" });
    toast(`${t("Sent to")} ${r.sent.length} ${t("supplier(s).")}`, "ok"); setPreview(null); });
  return (
    <Panel icon="send" tone="info" title={t("Invite suppliers")} sub={t("Each supplier gets a private link to submit their bid. No sign-in needed.")}>
      <form onSubmit={makePreview} className="iv-form">
        <label>{t("Suppliers (one per line: Name, email)")}<textarea name="vendors" rows={3} placeholder="Vendor D Electricals, bids@vendor-d.example" /></label>
        <div className="grid g2 u-gap-12"><label>{t("Bid deadline")}<input type="datetime-local" name="deadline" required />
          </label><label>{t("Grace period (hours)")}<input type="number" name="grace" defaultValue={0} min={0} max={72} /></label></div>
        <div><button><Icon name="eye" size={14} />{t("Preview invitations")}</button></div></form>
      {preview && <><h3>{t("Preview")}</h3><div className="iv-previews">{preview.map((o) => <div key={o.id} className="card pk-mail">
        <div className="small muted">{t("To")} {o.email}</div><b>{o.preview.subject}</b><pre className="small u-prewrap">{o.preview.body}</pre></div>)}</div>
        <button onClick={send}><Icon name="send" size={14} />{t("Send invitations")}</button></>}
    </Panel>
  );
}

export function InvitePanels({ id, bids, call }: { id: string; bids: BidsResponse; call: Call }) {
  return <div className="x-stack"><InvitedPanel bids={bids} call={call} /><InviteForm id={id} call={call} /></div>;
}
