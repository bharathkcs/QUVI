"use client";
/** Invite suppliers, in three plain steps: who (one row per supplier: name and email, with an optional supplier search),
 *  the bid deadline, then the private bid links. Creating the invitations gives each supplier a link to copy and send
 *  yourself; "Email the invitations" sends them from QUVI. Nothing is sent before you press a button. */
import { useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp } from "@/lib/app";
import type { InvitePreview, PackageRow } from "@/lib/models";
import { Icon } from "../icons";
import { Panel } from "../ui";
import { FindSuppliers } from "./find-suppliers";

export type Call = (fn: () => Promise<unknown>, msg?: string) => Promise<void>;
interface Row { key: number; name: string; email: string }
type Created = InvitePreview;

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const GRACE: [number, string][] = [[0, "No, close at the deadline"], [12, "Up to 12 hours late"], [24, "Up to 24 hours late"], [48, "Up to 48 hours late"]];
let nextKey = 1;
const blank = (name = ""): Row => ({ key: nextKey++, name, email: "" });

/** Copies text and says so; falls back to selecting nothing when the browser refuses (then the link stays visible). */
export function CopyButton({ text, label = "Copy link" }: { text: string; label?: string }) {
  const { t, toast } = useApp();
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); toast(t("Link copied. Paste it into your email to the supplier."), "ok"); }
    catch { toast(t("Could not copy. Select the link and copy it."), "bad"); }
  };
  return <button type="button" className="ghost sm" onClick={copy}><Icon name="copy" size={13} />{t(label)}</button>;
}

function SupplierRows({ rows, setRows }: { rows: Row[]; setRows: (r: Row[]) => void }) {
  const { t } = useApp();
  const edit = (k: number, f: "name" | "email", v: string) => setRows(rows.map((r) => (r.key === k ? { ...r, [f]: v } : r)));
  return (
    <div className="ivx-rows" role="group" aria-label={t("Suppliers to invite")}>
      <div className="ivx-row ivx-head" aria-hidden="true"><span>{t("Supplier name")}</span><span>{t("Email for bids")}</span><span /></div>
      {rows.map((r, i) => (
        <div key={r.key} className="ivx-row">
          <input aria-label={`${t("Supplier name")} ${i + 1}`} placeholder="Vendor D Electricals" maxLength={120} value={r.name} onChange={(e) => edit(r.key, "name", e.target.value)} />
          <input type="email" aria-label={`${t("Email")} ${i + 1}`} placeholder="bids@vendor-d.example" maxLength={200} value={r.email}
            onChange={(e) => edit(r.key, "email", e.target.value)} />
          <button type="button" className="ghost sm icon-only" aria-label={`${t("Remove supplier")} ${i + 1}`} disabled={rows.length === 1}
            onClick={() => setRows(rows.filter((x) => x.key !== r.key))}><Icon name="close" size={14} /></button>
        </div>))}
    </div>);
}

/** What is wrong with the form, in plain words, or "" when it can be created. */
function problem(rows: Row[], deadline: string, t: (k: string) => string): string {
  const filled = rows.filter((r) => r.name.trim() || r.email.trim());
  if (!filled.length) return t("Add at least one supplier with a name and an email.");
  if (filled.some((r) => !r.name.trim())) return t("Every supplier needs a name.");
  if (filled.some((r) => !EMAIL.test(r.email.trim()))) return t("Check the email addresses: one of them is not valid.");
  if (!deadline) return t("Choose the bid deadline.");
  if (new Date(deadline).getTime() <= Date.now()) return t("The bid deadline must be in the future.");
  return "";
}

function CreatedLinks({ created, onSend, onMore }: { created: Created[]; onSend: () => void; onMore: () => void }) {
  const { t } = useApp();
  return (
    <div className="ivx-done">
      <p className="ivx-ok"><Icon name="checkCircle" size={16} />{created.length} {t(created.length === 1 ? "bid link is ready." : "bid links are ready.")}{" "}
        {t("Copy a link to send it yourself, or email all of them from QUVI.")}</p>
      <ul className="ivx-links">{created.map((o) => (
        <li key={o.id}><div className="u-min0 grow"><b>{o.preview.subject}</b><span className="small muted">{t("To")} {o.email}</span>
          {o.link && <input className="ivx-link" readOnly value={o.link} aria-label={`${t("Bid link for")} ${o.email}`} onFocus={(e) => e.target.select()} />}
          <details><summary>{t("Read the email")}</summary><pre className="small u-prewrap">{o.preview.body}</pre></details></div>
          {o.link && <CopyButton text={o.link} />}</li>))}</ul>
      <div className="ivx-foot"><button type="button" onClick={onSend}><Icon name="send" size={14} />{t("Email the invitations")} ({created.length})</button>
        <button type="button" className="ghost" onClick={onMore}><Icon name="plus" size={14} />{t("Invite more suppliers")}</button></div>
    </div>);
}

function useInviteForm(id: string, call: Call) {
  const { t, toast } = useApp();
  const [rows, setRows] = useState<Row[]>([blank()]);
  const [deadline, setDeadline] = useState("");
  const [grace, setGrace] = useState(0);
  const [created, setCreated] = useState<Created[] | null>(null);
  const [busy, setBusy] = useState(false);
  const create = async () => {
    const why = problem(rows, deadline, t);
    if (why) { toast(why, "bad"); return; }
    const vendors = rows.filter((r) => r.name.trim()).map((r) => ({ name: r.name.trim(), email: r.email.trim() }));
    setBusy(true);
    try { setCreated(await api<Created[]>(`/packages/${id}/invites`, { method: "POST", body: { vendors, deadline: new Date(deadline).toISOString(), grace_hours: grace } })); }
    catch (er) { toast(errorText(er), "bad"); } finally { setBusy(false); }
  };
  const send = () => call(async () => { const r = await api<{ sent: unknown[] }>(`/packages/${id}/invites/send`, { method: "POST" });
    toast(`${t("Emailed")} ${r.sent.length} ${t("supplier(s).")}`, "ok"); setCreated(null); setRows([blank()]); });
  const addNames = (names: string[]) => setRows([...rows.filter((r) => r.name.trim() || r.email.trim()), ...names.map((n) => blank(n))]);
  return { rows, setRows, deadline, setDeadline, grace, setGrace, created, setCreated, busy, create, send, addNames };
}

export function InviteForm({ id, p, call }: { id: string; p: PackageRow; call: Call }) {
  const { t } = useApp();
  const f = useInviteForm(id, call);
  const [find, setFind] = useState(false);
  return (
    <Panel icon="send" tone="info" title={t("Invite suppliers")} sub={t("Each supplier gets a private link to send their bid. They do not need an account.")}>
      <div className="ivx" id="supplier-invite">
        {f.created ? <CreatedLinks created={f.created} onSend={f.send} onMore={() => f.setCreated(null)} /> : <>
          <section className="ivx-sec"><h3><span className="ivx-n">1</span>{t("Who to invite")}</h3>
            <SupplierRows rows={f.rows} setRows={f.setRows} />
            <div className="ivx-tools"><button type="button" className="ghost sm" onClick={() => f.setRows([...f.rows, blank()])}><Icon name="plus" size={13} />{t("Add another supplier")}</button>
              <button type="button" className="ghost sm" aria-expanded={find} onClick={() => setFind(!find)}><Icon name="search" size={13} />{t(find ? "Hide supplier search" : "Find new suppliers")}</button></div>
            {find && <FindSuppliers p={p} onAdd={(names) => { f.addNames(names); setFind(false); }} />}</section>
          <section className="ivx-sec"><h3><span className="ivx-n">2</span>{t("Bid deadline")}</h3>
            <div className="ivx-grid"><label>{t("Bids are due by")}<input type="datetime-local" value={f.deadline} onChange={(e) => f.setDeadline(e.target.value)} /></label>
              <label>{t("Accept late bids?")}<select value={f.grace} onChange={(e) => f.setGrace(+e.target.value)}>{GRACE.map(([h, l]) => <option key={h} value={h}>{t(l)}</option>)}</select></label></div></section>
          <div className="ivx-foot"><button type="button" disabled={f.busy} onClick={f.create}><Icon name="link" size={14} />{t(f.busy ? "Creating…" : "Create bid links")}</button>
            <span className="small muted">{t("Next you can copy each link or email them all.")}</span></div></>}
      </div>
    </Panel>);
}
