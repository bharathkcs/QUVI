"use client";
/** Console page "Admins": everyone who may open this console, and adding or removing admins. Changes apply within a
 *  few seconds; admins from the server settings are shown but can only be changed there. */
import { FormEvent, useState } from "react";
import { useApp, useLoad } from "@/lib/app";
import { useClientPage, when } from "./paged";
import { adminApi, Card, Chip, PageHead, useAdmin } from "./common";

interface AdminRow { email: string; level: "full" | "view"; source: "server" | "console"; name: string | null; has_account: boolean;
  last_seen_at: string | null; you: boolean }

function AddAdmin({ reload }: { reload: () => void }) {
  const { readOnly } = useAdmin();
  const { toast, confirm } = useApp();
  const [email, setEmail] = useState("");
  const [level, setLevel] = useState<"full" | "view">("full");
  const add = async (e: FormEvent) => {
    e.preventDefault();
    const what = level === "full" ? "full admin access (can change every setting)" : "view-only admin access";
    if (!(await confirm({ title: "Give admin access?", body: `${email.trim()} gets ${what}. They see the Admin console in their menu within a few seconds.`, confirmLabel: "Give access" }))) return;
    try { await adminApi("/admins", { method: "POST", body: { email: email.trim(), level } }); setEmail(""); toast("Admin added.", "ok"); reload(); }
    catch (er) { toast(er instanceof Error ? er.message : String(er), "bad"); }
  };
  return (<Card title="Add an admin">
    <form className="row adm-add" onSubmit={add}>
      <label className="grow">Their email<input type="email" required value={email} disabled={readOnly} placeholder="name@company.com" onChange={(e) => setEmail(e.target.value)} /></label>
      <label>Access<select value={level} disabled={readOnly} onChange={(e) => setLevel(e.target.value as "full" | "view")}>
        <option value="full">Full: can change settings</option><option value="view">View only</option></select></label>
      <button disabled={readOnly || !email.trim()}>Give access</button></form>
    <p className="small muted">The person must have signed up to QUVI first (with the same email). This keeps anyone else from claiming an admin address.</p>
  </Card>);
}

export function Admins() {
  const { readOnly } = useAdmin();
  const { toast, confirm } = useApp();
  const [rows, err, reload] = useLoad(() => adminApi<AdminRow[]>("/admins"), []);
  const pg = useClientPage(rows || []);
  const remove = async (r: AdminRow) => {
    if (!(await confirm({ title: "Remove admin access?", body: `${r.email} can no longer open the admin console. Their normal account stays.`, confirmLabel: "Remove", danger: true }))) return;
    try { await adminApi(`/admins/${encodeURIComponent(r.email)}`, { method: "DELETE" }); toast("Admin removed.", "ok"); reload(); }
    catch (er) { toast(er instanceof Error ? er.message : String(er), "bad"); }
  };
  return (<><PageHead title="Admins" sub="Who can open this console. Add or remove admins here; it takes effect within a few seconds." />
    <AddAdmin reload={reload} />
    <Card title="Current admins">{err ? <p className="err">Could not load the admins.</p> : !rows ? <p className="muted">Loading…</p> : (
      <div className="admin-tablewrap"><table className="admin-table"><thead><tr><th>Email</th><th>Access</th><th>Added in</th><th>Last seen</th><th><span className="sr-only">Actions</span></th></tr></thead>
        <tbody>{pg.rows.map((r) => (<tr key={r.email}>
          <td><b>{r.name || r.email}</b>{r.name && <div className="small muted">{r.email}</div>}{r.you && <Chip tone="ok">you</Chip>}</td>
          <td><Chip tone={r.level === "full" ? "ok" : "grey"}>{r.level === "full" ? "Full" : "View only"}</Chip></td>
          <td className="small">{r.source === "server" ? "Server settings (fixed)" : "This console"}</td>
          <td className="small">{r.has_account ? (r.last_seen_at ? when(r.last_seen_at) : "never") : "no account yet"}</td>
          <td>{r.source === "console" && !r.you && <button type="button" className="ghost sm" disabled={readOnly} onClick={() => remove(r)}>Remove</button>}</td>
        </tr>))}</tbody></table>{pg.pager}</div>)}</Card></>);
}
