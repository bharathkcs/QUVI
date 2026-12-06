"use client";
/** Console pages for users, projects, live people and the announcement / places editors. */
import { FormEvent, useState } from "react";
import { useApp, useLoad } from "@/lib/app";
import { adminApi, Card, Rec, useAdmin } from "./common";
import type { AdminProject, AdminUser, Announcement, LiveVisitor, PersonEvent, PersonSummary } from "@/lib/types";

function errMsg(e: unknown) { return e instanceof Error ? e.message : String(e); }

const DAY_MS = 864e5;
const ACTIVE_DAYS = 30;
const when = (iso?: string | null) => (iso ? new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" }) : "—");
const isActive = (x: AdminUser) => !!x.last_seen_at && Date.now() - new Date(x.last_seen_at).getTime() < ACTIVE_DAYS * DAY_MS;

/** Totals: how many registered, how many really used it in the last 30 days, how many never came back after signing up. */
function UserTotals({ u }: { u: AdminUser[] }) {
  const active = u.filter(isActive).length;
  const never = u.filter((x) => !x.last_seen_at).length;
  const items: [string, number, string][] = [["Registered", u.length, "iris"], [`Active (last ${ACTIVE_DAYS} days)`, active, "green"],
    ["Signed up, never used", never, "amber"], ["Blocked", u.filter((x) => x.status === "blocked").length, "rose"]];
  return <div className="ad-totals">{items.map(([k, n, h]) => <div key={k} className={`ad-total hue-${h}`}><b>{n}</b><span>{k}</span></div>)}</div>;
}

function UserActions({ x, reload }: { x: AdminUser; reload: () => void }) {
  const { promptText, toast, confirm } = useApp();
  const block = async () => {
    const reason = await promptText({ title: "Block this user?", label: "Reason for blocking", minLength: 2, confirmLabel: "Block", danger: true });
    if (reason === null) return;
    await adminApi(`/users/${x.id}/block`, { method: "POST", body: { reason } }); reload();
  };
  const reset = async () => {
    if (!(await confirm({ title: "Reset this password?", body: "Their sessions end; the next sign-in sets a new password or PIN.", confirmLabel: "Reset" }))) return;
    await adminApi(`/users/${x.id}/reset-password`, { method: "POST" }); toast("Password cleared."); reload();
  };
  if (x.status === "blocked") return <button type="button" className="ghost" onClick={async () => { await adminApi(`/users/${x.id}/unblock`, { method: "POST" }); reload(); }}>Unblock</button>;
  return (<><button type="button" className="ghost" onClick={block}>Block</button>{" "}
    <button type="button" className="ghost" onClick={async () => { await adminApi(`/users/${x.id}/signout`, { method: "POST" }); toast("Signed out."); }}>Sign out</button>{" "}
    <button type="button" className="ghost" onClick={reset}>Reset password</button></>);
}

const csvCell = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
function exportUsers(u: AdminUser[]) {
  const rows = [["Name", "Email", "Status", "Joined", "Sign-ins", "Last sign-in", "Last seen"],
    ...u.map((x) => [x.name, x.email, x.status, x.created_at, x.sign_ins ?? 0, x.last_sign_in, x.last_seen_at])];
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([rows.map((r) => r.map(csvCell).join(",")).join("\n")], { type: "text/csv" }));
  a.download = "users.csv"; a.click(); URL.revokeObjectURL(a.href);
}

export function Users() {
  const { readOnly } = useAdmin();
  const [q, setQ] = useState("");
  const [u, , reload] = useLoad(() => adminApi<AdminUser[]>("/users"), []);
  if (!u) return <p className="muted">Loading…</p>;
  const needle = q.trim().toLowerCase();
  const shown = needle ? u.filter((x) => `${x.name} ${x.email}`.toLowerCase().includes(needle)) : u;
  return (<><h1>Users</h1><UserTotals u={u} />
    <Card><div className="ad-tools"><input type="search" placeholder="Search name or email" aria-label="Search users" value={q} onChange={(e) => setQ(e.target.value)} />
      <span className="muted small">{shown.length} of {u.length}</span><button type="button" className="ghost" onClick={() => exportUsers(shown)}>Export CSV</button></div>
      <table><thead><tr><th>Name</th><th>Email</th><th>Joined</th><th className="num">Sign-ins</th><th>Last sign-in</th><th>Last seen</th><th>Status</th><th /></tr></thead>
        <tbody>{shown.map((x) => (
          <tr key={x.id}><td>{x.name || "—"}</td><td>{x.email}</td><td className="small">{when(x.created_at)}</td><td className="num">{x.sign_ins ?? 0}</td>
            <td className="small">{when(x.last_sign_in)}</td><td className="small">{when(x.last_seen_at)}</td>
            <td><span className={`chip nodot ${x.status === "blocked" ? "bad" : isActive(x) ? "ok" : x.last_seen_at ? "" : "warn"}`}>{x.status === "blocked" ? "Blocked" : isActive(x) ? "Active" : x.last_seen_at ? "Inactive" : "Never used"}</span></td>
            <td>{!readOnly && <UserActions x={x} reload={reload} />}</td></tr>))}</tbody></table></Card></>);
}

export function Projects() {
  const { readOnly } = useAdmin();
  const [p, , reload] = useLoad(() => adminApi<AdminProject[]>("/projects"), []);
  if (!p) return <p className="muted">Loading…</p>;
  return (<><h1>Projects and data</h1><Card><table><thead><tr><th>Project</th><th>Owner</th><th>Status</th><th /></tr></thead><tbody>{p.map((x) => (
    <tr key={x.id}><td>{x.name}</td><td>{x.owner}</td><td>{x.archived ? "archived" : "active"}</td>
      <td>{!readOnly && <button type="button" className="ghost" onClick={async () => { await adminApi(`/projects/${x.id}/${x.archived ? "restore" : "archive"}`, { method: "POST" }); reload(); }}>{x.archived ? "Restore" : "Archive"}</button>}</td></tr>))}</tbody></table></Card></>);
}

export function People() {
  const [d] = useLoad(async () => { const [live, ppl] = await Promise.all([adminApi<LiveVisitor[]>("/analytics/live"), adminApi<PersonSummary[]>("/analytics/people")]); return { live, ppl }; }, []);
  const [tl, setTl] = useState<PersonEvent[] | null>(null);
  if (!d) return <p className="muted">Loading…</p>;
  return (<><h1>People and live now</h1>
    <Card title="Live now (last 5 minutes)"><table><thead><tr><th>Who</th><th>Page</th><th>City</th><th>Device</th><th>Browser</th></tr></thead><tbody>
      {d.live.map((x, i) => <tr key={i}><td>{x.user}</td><td className="mono">{x.path}</td><td>{x.city || "unknown"}</td><td>{x.os} · {x.device}</td><td>{x.browser}</td></tr>)}
      {!d.live.length && <tr><td className="muted">Nobody right now.</td></tr>}</tbody></table></Card>
    <Card title="People"><table><thead><tr><th>Name</th><th>Last seen</th><th>Requests</th><th>City</th><th>Device</th><th>Most used</th></tr></thead><tbody>{d.ppl.map((x) => (
      <tr key={x.id}><td><button type="button" className="link" onClick={async () => setTl(await adminApi<PersonEvent[]>(`/analytics/people/${x.id}`))}>{x.name}</button><div className="small muted">{x.email || ""}</div></td>
        <td className="small">{x.last_seen}</td><td>{x.requests}</td><td>{x.city || "unknown"}</td><td>{x.device} · {x.browser}</td><td className="small mono">{x.top_paths.join(" ")}</td></tr>))}</tbody></table></Card>
    {tl && <Card title="Timeline"><table><tbody>{tl.map((e, i) => <tr key={i}><td className="small">{e.at}</td><td>{e.method}</td><td className="mono">{e.path}</td><td>{e.status}</td></tr>)}</tbody></table></Card>}</>);
}

export function Announcements() {
  const { readOnly } = useAdmin();
  const { toast } = useApp();
  const [a, , reload] = useLoad(() => adminApi<Announcement[]>("/announcements"), []);
  if (!a) return <p className="muted">Loading…</p>;
  const create = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault(); const form = e.currentTarget;
    const f = Object.fromEntries(new FormData(form)) as Record<string, unknown>;
    for (const k of ["starts_at", "ends_at"]) f[k] = f[k] ? new Date(String(f[k])).toISOString() : null;
    try { await adminApi("/announcements", { method: "POST", body: f }); form.reset(); reload(); } catch (er) { toast(errMsg(er), "bad"); }
  };
  return (<><h1>Announcements</h1><Card><table><thead><tr><th>Text</th><th>Tone</th><th>Window</th><th>Active</th><th /></tr></thead><tbody>{a.map((x) => (
    <tr key={x.id}><td>{x.text}</td><td>{x.tone}</td><td className="small">{x.starts_at || "now"} → {x.ends_at || "until removed"}</td><td>{String(x.active)}</td>
      <td>{!readOnly && <button type="button" className="ghost" onClick={async () => { await adminApi(`/announcements/${x.id}`, { method: "DELETE" }); reload(); }}>Remove</button>}</td></tr>))}</tbody></table></Card>
    {!readOnly && <form className="card" onSubmit={create}><h2>New announcement</h2><label>Text<input name="text" required /></label>
      <div className="grid g3"><label>Tone<select name="tone"><option>info</option><option>warning</option><option>critical</option></select></label>
        <label>Starts<input type="datetime-local" name="starts_at" /></label><label>Ends<input type="datetime-local" name="ends_at" /></label></div><button>Publish</button></form>}</>);
}

export function Places() {
  const { readOnly, setKey } = useAdmin();
  const { toast } = useApp();
  const [p] = useLoad(() => adminApi<Rec>("/places"), []);
  const [draft, setDraft] = useState<Record<string, string>>({});
  if (!p) return <p className="muted">Loading…</p>;
  const save = (k: string) => { try { setKey(`places.${k}`, JSON.parse(draft[k] ?? JSON.stringify(p[k], null, 1))); } catch { toast("Not valid JSON.", "bad"); } };
  return (<><h1>Places and routes</h1><p className="small muted">Ports, chokepoints, cities and sea lanes used by Global Watch and delivery risk. Saved values replace the built-in lists; Global Watch rebuilds its watch list on the next poll.</p>
    {["geo_points", "lanes"].map((k) => (<Card key={k} title={k === "lanes" ? "Sea lanes" : "Places"}>
      <textarea rows={14} className="mono" disabled={readOnly} aria-label={k} value={draft[k] ?? JSON.stringify(p[k], null, 1)} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} />
      <button type="button" disabled={readOnly} onClick={() => save(k)}>Save</button></Card>))}</>);
}

