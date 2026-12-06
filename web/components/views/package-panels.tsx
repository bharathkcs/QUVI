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
import type { BidRow, BidsResponse, InvitePreview, LevelingEnvelope, PackageRow, VendorDetail, VendorRow } from "@/lib/models";

export type Call = (fn: () => Promise<unknown>, msg?: string) => Promise<void>;

const CHECK_LOOK: Record<string, [string, string, IconName]> = { pass: ["Passed", "ok", "checkCircle"], fail: ["Failed", "bad", "xCircle"] };

export function VendorDrawer({ vid }: { vid: string }) {
  const { t } = useApp();
  const [v] = useLoad(() => api<VendorDetail>(`/vendors/${vid}`), [vid]);
  if (!v) return <Skeleton rows={2} height={90} />;
  const a = v.assessment?.result || {};
  const pct = a.checks_completed_pct ?? 0;
  return (
    <div className="pk-vd">
      <div className="pk-vd-sum"><TrustBadge label={v.label} />
        <div className="pk-vd-meter" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} aria-label={t("Checks completed")}><span style={{ width: `${pct}%` }} /></div>
        <span className="small muted">{pct}% {t("of checks completed")}</span></div>
      {(a.reasons || []).length > 0 && <><h3>{t("Why")}</h3><ul className="pk-vd-why">{(a.reasons ?? []).map((r) => <li key={r.code} className={r.severity === "hard" ? "bad" : ""}>
        <Icon name={r.severity === "hard" ? "xCircle" : "alert"} size={14} />{r.text}</li>)}</ul></>}
      <h3>{t("Checks")}</h3>
      <ul className="pk-vd-checks">{v.checks.map((c) => { const [label, tone, icon] = CHECK_LOOK[c.result] || [humanize(c.result), "grey", "help"]; return (
        <li key={c.type}><span className={`ptile ${tone}`}><Icon name={icon as IconName} size={14} /></span>
          <div className="grow u-min0"><b>{humanize(c.type)}</b>{c.evidence && <div className="small muted">{c.evidence}</div>}
            <div className="small">{t("Source")}: {c.source_name || <span className="na">{t("Not checked yet")}</span>}</div></div>
          <span className={`chip nodot ${tone}`}>{t(label)}</span></li>); })}</ul>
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

interface BidRowProps { b: BidRow; v?: VendorRow; lev: LevelingEnvelope | null; open: boolean; toggle: () => void }

function BidLine({ b, v, lev, open, toggle }: BidRowProps) {
  const { t } = useApp();
  const fmt = useFmtDate();
  const lv = lev?.result.vendors.find((x) => x.vendor === b.vendor);
  const rec = lev?.result.recommended?.vendor === b.vendor;
  const na = (s: string) => <span className="na">{t(s)}</span>;
  return (
    <Fragment>
      <tr className={open ? "open" : ""}>
        <td><b>{b.vendor}</b>{rec && <> <Badge tone="neutral">{t("Recommended")}</Badge></>}{b.late && <> <Badge tone="crit">{t("Late")}</Badge></>}</td>
        <td>{v ? <TrustBadge label={v.label} /> : na("Not checked yet")}</td>
        <td className="num tnum">{lv ? inr(lv.quoted_total) : na("Sealed until deadline")}</td>
        <td className="num tnum">{lv?.leveled_total != null ? <b>{inr(lv.leveled_total)}</b> : na(lv ? "Not comparable yet" : "After opening")}</td>
        <td>{lv?.delivery_weeks ? `${lv.delivery_weeks} ${t("weeks")}` : na("Not stated")}</td>
        <td className="nowrap small">{fmt(b.received_at)}<div className="muted mono">{b.receipt_no} · v{b.version}</div></td>
        <td className="num">{v?.id && <button className="ghost sm" data-vendor={v.id} aria-expanded={open} onClick={toggle}>
          {t(open ? "Hide checks" : "View checks")}<Icon name={open ? "chevronUp" : "chevronDown"} size={13} /></button>}</td>
      </tr>
      {open && v?.id && <tr className="detail-row"><td colSpan={7}><div className="row-detail">
        {lv && lv.conditions.length > 0 && <><h3>{t("Conditions in this bid")}</h3><ul className="pk-ul">{lv.conditions.map((c) => <li key={c.text}>{c.text}</li>)}</ul></>}
        <VendorDrawer vid={v.id} /></div></td></tr>}
    </Fragment>);
}

interface BidsProps { id: string; p: PackageRow; bids: BidsResponse; vendors: VendorRow[]; lev: LevelingEnvelope | null; call: Call }

export function BidsPanel({ id, p, bids, vendors, lev, call }: BidsProps) {
  const { t, promptText } = useApp();
  const [open, setOpen] = useState<string | null>(null);
  const vBy = Object.fromEntries(vendors.map((v) => [v.name, v]));
  const openEarly = async () => {
    const reason = await promptText({ title: t("Open bids before the deadline?"), body: t("This is logged with your name and shown to reviewers."),
      label: t("Reason"), minLength: 5, confirmLabel: t("Open early"), danger: true });
    if (reason) call(() => api(`/packages/${id}/open-early`, { method: "POST", body: { reason } }), "Bids opened.");
  };
  return (
    <div className="x-stack">
      {(bids.not_yet_submitted.length > 0 || p.status === "open") && <div className="x-note"><Icon name="clock" size={16} />
        <div className="grow">{bids.not_yet_submitted.length > 0 ? <><b>{t("Still waiting for")}</b> {bids.not_yet_submitted.join(", ")}</> : t("All invited suppliers have bid.")}</div>
        {p.status === "open" && <button className="ghost sm" id="early" onClick={openEarly}>{t("Open early")}</button>}</div>}
      <Section title={t("Bids received")} total={bids.bids.length}>
        {bids.bids.length ? <table className="x-table">
          <thead><tr><th>{t("Supplier")}</th><th>{t("Supplier checks")}</th><th className="num">{t("Quoted")}</th><th className="num">{t("True price")}</th>
            <th>{t("Delivery")}</th><th>{t("Received")}</th><th /></tr></thead>
          <tbody>{bids.bids.map((b) => <BidLine key={b.id} b={b} v={vBy[b.vendor]} lev={lev} open={open === b.id} toggle={() => setOpen(open === b.id ? null : b.id)} />)}</tbody>
        </table> : <Empty icon="mail" tone="grey" title={t("No bids yet.")} hint={t("Bids appear here the moment a supplier submits through their link.")} />}
      </Section>
    </div>
  );
}

function InvitedPanel({ bids, call }: { bids: BidsResponse; call: Call }) {
  const { t } = useApp();
  const fmt = useFmtDate();
  const sub = bids.tracker.filter((x) => x.status === "submitted").length;
  const step = (v?: string | null, reached = false) => (v ? fmt(v) : reached ? t("Yes") : <span className="na">{t("Not yet")}</span>);
  return (
    <Section title={t("Invited suppliers")} total={bids.tracker.length} extra={<span className="small muted">{sub} {t("of")} {bids.tracker.length} {t("have submitted a bid")}</span>}>
      {bids.tracker.length ? <table className="x-table">
        <thead><tr><th>{t("Supplier")}</th><th>{t("Email")}</th><th>{t("Opened the link")}</th><th>{t("Bid submitted")}</th><th /></tr></thead>
        <tbody>{bids.tracker.map((x) => <tr key={x.id}>
          <td><b>{x.vendor}</b></td><td className="small">{x.email}</td>
          <td className="nowrap">{step(x.opened_at, x.status === "submitted")}</td><td className="nowrap">{step(x.submitted_at)}</td>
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
      <form onSubmit={makePreview} className="stack">
        <label>{t("Suppliers (one per line: Name, email)")}<textarea name="vendors" rows={3} placeholder="Vendor D Electricals, bids@vendor-d.example" /></label>
        <div className="grid g2 u-gap-12"><label>{t("Bid deadline")}<input type="datetime-local" name="deadline" required />
          </label><label>{t("Grace period (hours)")}<input type="number" name="grace" defaultValue={0} min={0} max={72} /></label></div>
        <div><button><Icon name="eye" size={14} />{t("Preview invitations")}</button></div></form>
      {preview && <><h3>{t("Preview")}</h3>{preview.map((o) => <div key={o.id} className="card pk-mail">
        <div className="small muted">{t("To")} {o.email}</div><b>{o.preview.subject}</b><pre className="small u-prewrap">{o.preview.body}</pre></div>)}
        <button onClick={send}><Icon name="send" size={14} />{t("Send invitations")}</button></>}
    </Panel>
  );
}

export function InvitePanels({ id, bids, call }: { id: string; bids: BidsResponse; call: Call }) {
  return <div className="x-stack"><InvitedPanel bids={bids} call={call} /><InviteForm id={id} call={call} /></div>;
}
