"use client";
/** Console pages for accounts, projects, live people and the announcement / places editors. Every list is paged
 *  (10 a page): accounts, projects and people in the database, the short lists in the browser. */
import { FormEvent, useState } from "react";
import { useApp, useLoad } from "@/lib/app";
import { adminApi, Card, Chip, Empty, PageHead, Rec, Tone, useAdmin } from "./common";
import { Col, Pick, SearchBox, ServerList, useClientPage, useServerPage, PageOf } from "./paged";
import type { AdminProject, AdminUser, Announcement, LiveVisitor, PersonEvent, PersonSummary } from "@/lib/types";
import { Tile } from "./overview";

function errMsg(e: unknown) { return e instanceof Error ? e.message : String(e); }

const DAY_MS = 864e5;
const ACTIVE_DAYS = 30;
const when = (iso?: string | null) => (iso ? new Date(iso).toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" }) : "—");
/** "/api/v1/projects/<id>/packages" -> "projects › packages": no API prefix, no ids, so the people tables stay narrow. */
const ID_SEGMENT = /^([0-9a-f]{12,}|[0-9a-f-]{32,36}|\d+)$/i;
export function pathLabel(path: string): string {
  const parts = path.split("?")[0].replace(/^\/api\/v\d+/, "").split("/").filter((s) => s && !ID_SEGMENT.test(s));
  return parts.length ? parts.join(" › ").replace(/[-_]/g, " ") : "home";
}
const PathText = ({ path }: { path: string }) => <span className="small adm-wrap" title={path}>{pathLabel(path)}</span>;
const isActive = (x: AdminUser) => !!x.last_seen_at && Date.now() - new Date(x.last_seen_at).getTime() < ACTIVE_DAYS * DAY_MS;

interface UsersPage extends PageOf<AdminUser> { totals: { all: number; active: number; blocked: number; new_7d: number } }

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
  if (x.status === "blocked") return <button type="button" className="ghost sm" onClick={async () => { await adminApi(`/users/${x.id}/unblock`, { method: "POST" }); reload(); }}>Unblock</button>;
  return (<span className="adm-actions"><button type="button" className="ghost sm" onClick={block}>Block</button>
    <button type="button" className="ghost sm" onClick={async () => { await adminApi(`/users/${x.id}/signout`, { method: "POST" }); toast("Signed out."); }}>Sign out</button>
    <button type="button" className="ghost sm" onClick={reset}>Reset password</button></span>);
}

const csvCell = (v: unknown) => `"${String(v ?? "").replace(/"/g, '""')}"`;
/** Every account, fetched only when the admin asks for the file. */
async function exportUsers() {
  const u = await adminApi<AdminUser[]>("/users");
  const rows = [["Name", "Email", "Status", "Joined", "Sign-ins", "Last sign-in", "Last seen"],
    ...u.map((x) => [x.name, x.email, x.status, x.created_at, x.sign_ins ?? 0, x.last_sign_in, x.last_seen_at])];
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([rows.map((r) => r.map(csvCell).join(",")).join("\n")], { type: "text/csv" }));
  a.download = "accounts.csv"; a.click(); URL.revokeObjectURL(a.href);
}

const userState = (x: AdminUser): [Tone, string] => x.status === "blocked" ? ["bad", "Blocked"] : isActive(x) ? ["ok", "Active"] : x.last_seen_at ? ["grey", "Inactive"] : ["warn", "Never used"];
const SORTS: [string, string][] = [["joined", "Newest first"], ["seen", "Last seen"], ["name", "Name"], ["email", "Email"]];
const STATUSES: [string, string][] = [["", "All"], ["active", "Active"], ["blocked", "Blocked"]];

export function Users() {
  const { readOnly } = useAdmin();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const [sort, setSort] = useState("joined");
  const { data, err, reload, pager } = useServerPage<UsersPage>("/pages/users", { q, status, sort, desc: sort === "name" || sort === "email" ? "false" : "true" });
  const cols: Col<AdminUser>[] = [
    ["Name", (x) => <><b>{x.name || "—"}</b><div className="small muted adm-wrap">{x.email}</div></>],
    ["Joined", (x) => <span className="small">{when(x.created_at)}</span>],
    ["Sign-ins", (x) => x.sign_ins ?? 0, "num"],
    ["Last sign-in", (x) => <span className="small">{when(x.last_sign_in)}</span>],
    ["Last seen", (x) => <span className="small">{when(x.last_seen_at)}</span>],
    ["Status", (x) => <Chip tone={userState(x)[0]}>{userState(x)[1]}</Chip>],
    ["Actions", (x) => (!readOnly ? <UserActions x={x} reload={reload} /> : null)],
  ];
  const t = data?.totals;
  return (<><PageHead title="Accounts" sub="Everyone who has registered, with how often they come back."><button type="button" className="ghost" onClick={exportUsers}>Export CSV</button></PageHead>
    {t && <div className="adm-tiles"><Tile label="Registered" value={t.all} color="var(--c-iris)" /><Tile label="Active accounts" value={t.active} color="var(--ok)" />
      <Tile label="New in 7 days" value={t.new_7d} color="var(--c-teal)" /><Tile label="Blocked" value={t.blocked} color="var(--c-rose)" /></div>}
    <Card><div className="admin-filters"><SearchBox onSearch={setQ} placeholder="Search name or email" />
      <Pick label="Status" value={status} options={STATUSES} onChange={setStatus} /><Pick label="Sort by" value={sort} options={SORTS} onChange={setSort} /></div>
      <ServerList data={data} err={err} cols={cols} rowKey={(x) => x.id} empty="No accounts match." pager={pager} /></Card></>);
}

export function Projects() {
  const { readOnly } = useAdmin();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const { data, err, reload, pager } = useServerPage<PageOf<AdminProject>>("/pages/projects", { q, status });
  const cols: Col<AdminProject>[] = [
    ["Project", (x) => <b className="adm-wrap">{x.name}</b>], ["Owner", (x) => <span className="adm-wrap">{x.owner || "—"}</span>],
    ["Status", (x) => <Chip tone={x.archived ? "grey" : "ok"}>{x.archived ? "Archived" : "Active"}</Chip>],
    ["", (x) => (!readOnly ? <button type="button" className="ghost sm" onClick={async () => { await adminApi(`/projects/${x.id}/${x.archived ? "restore" : "archive"}`, { method: "POST" }); reload(); }}>{x.archived ? "Restore" : "Archive"}</button> : null)],
  ];
  return (<><PageHead title="Projects and data" sub={data ? `${data.total} projects.` : "Every project on this server."} />
    <Card><div className="admin-filters"><SearchBox onSearch={setQ} placeholder="Search project or owner" />
      <Pick label="Status" value={status} options={[["", "All"], ["active", "Active"], ["archived", "Archived"]]} onChange={setStatus} /></div>
      <ServerList data={data} err={err} cols={cols} rowKey={(x) => x.id} empty="No projects match." pager={pager} /></Card></>);
}

const LIVE_COLS: Col<LiveVisitor>[] = [["Who", (x) => <b>{x.user}</b>], ["Page", (x) => <PathText path={x.path} />],
  ["City", (x) => <span className="adm-nowrap">{x.city || "Unknown"}</span>], ["Device", (x) => `${x.os || "?"} · ${x.device || "?"}`], ["Browser", (x) => x.browser || "—"], ["Seen", (x) => <span className="small">{when(x.at)}</span>]];

function Timeline({ who, onClose }: { who: PersonSummary; onClose: () => void }) {
  const { data, err, pager } = useServerPage<PageOf<PersonEvent>>(`/pages/people/${who.id}`, {});
  const cols: Col<PersonEvent>[] = [["When", (e) => <span className="small">{when(e.at)}</span>], ["Action", (e) => e.method],
    ["Page", (e) => <PathText path={e.path} />], ["Result", (e) => e.status || "—", "num"]];
  return (<Card title={`Timeline: ${who.name}`}><div className="adm-bar"><span className="grow" /><button type="button" className="ghost sm" onClick={onClose}>Close</button></div>
    <ServerList data={data} err={err} cols={cols} rowKey={(e) => `${e.at}${e.path}`} empty="No activity recorded." pager={pager} /></Card>);
}

export function People() {
  const [live, liveErr] = useLoad(() => adminApi<LiveVisitor[]>("/analytics/live"), []);
  const liveP = useClientPage(live || []);
  const [q, setQ] = useState("");
  const { data, err, pager } = useServerPage<PageOf<PersonSummary>>("/pages/people", { q });
  const [who, setWho] = useState<PersonSummary | null>(null);
  const cols: Col<PersonSummary>[] = [
    ["Name", (x) => <><button type="button" className="link" onClick={() => setWho(x)}>{x.name}</button><div className="small muted adm-wrap">{x.email || ""}</div></>],
    ["Last seen", (x) => <span className="small">{when(x.last_seen)}</span>], ["Requests", (x) => x.requests.toLocaleString(), "num"],
    ["City", (x) => <span className="adm-nowrap">{x.city || "Unknown"}</span>], ["Device", (x) => `${x.device || "?"} · ${x.browser || "?"}`],
    ["Most used", (x) => <span className="adm-paths">{x.top_paths.map((p) => <span key={p} className="adm-path" title={p}>{pathLabel(p)}</span>)}</span>],
  ];
  return (<><PageHead title="Live now" sub="Who is on the app right now, and what each person uses most. Click a name for their timeline." />
    <Card title="Live now (last 5 minutes)">{liveErr ? <p className="err">Could not load who is live.</p> : !live ? <p className="muted">Loading…</p>
      : <>{live.length ? <PagedTableLite rows={liveP.rows} /> : <Empty>Nobody is on the app right now.</Empty>}{liveP.pager}</>}</Card>
    {who && <Timeline key={who.id} who={who} onClose={() => setWho(null)} />}
    <Card title="People"><div className="admin-filters"><SearchBox onSearch={setQ} placeholder="Search name or email" /></div>
      <ServerList data={data} err={err} cols={cols} rowKey={(x) => x.id} empty="No signed-in activity yet." pager={pager} /></Card></>);
}

function PagedTableLite({ rows }: { rows: LiveVisitor[] }) {
  return (<div className="admin-tablewrap"><table className="admin-table"><thead><tr>{LIVE_COLS.map(([h]) => <th key={h}>{h}</th>)}</tr></thead>
    <tbody>{rows.map((x, i) => <tr key={i}>{LIVE_COLS.map(([h, c]) => <td key={h}>{c(x)}</td>)}</tr>)}</tbody></table></div>);
}

export function Announcements() {
  const { readOnly } = useAdmin();
  const { toast } = useApp();
  const [a, , reload] = useLoad(() => adminApi<Announcement[]>("/announcements"), []);
  const pg = useClientPage(a || []);
  if (!a) return <p className="muted">Loading…</p>;
  const create = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault(); const form = e.currentTarget;
    const f = Object.fromEntries(new FormData(form)) as Record<string, unknown>;
    for (const k of ["starts_at", "ends_at"]) f[k] = f[k] ? new Date(String(f[k])).toISOString() : null;
    try { await adminApi("/announcements", { method: "POST", body: f }); form.reset(); reload(); } catch (er) { toast(errMsg(er), "bad"); }
  };
  return (<><PageHead title="Announcements" sub="Banners shown to everyone during the window you set." /><Card><div className="admin-tablewrap"><table className="admin-table"><thead><tr><th>Text</th><th>Tone</th><th>Window</th><th>Active</th><th /></tr></thead><tbody>{pg.rows.map((x) => (
    <tr key={x.id}><td>{x.text}</td><td>{x.tone}</td><td className="small">{x.starts_at ? when(x.starts_at) : "now"} → {x.ends_at ? when(x.ends_at) : "until removed"}</td><td><Chip tone={x.active ? "ok" : "grey"}>{x.active ? "Showing" : "Off"}</Chip></td>
      <td>{!readOnly && <button type="button" className="ghost sm" onClick={async () => { await adminApi(`/announcements/${x.id}`, { method: "DELETE" }); reload(); }}>Remove</button>}</td></tr>))}
    {!a.length && <tr><td colSpan={5}><Empty>No announcements.</Empty></td></tr>}</tbody></table></div>{pg.pager}</Card>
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
  return (<><PageHead title="Places and routes" sub="Ports, chokepoints, cities and sea lanes used by Global watch and Delivery risk. Saved values replace the built-in lists." />
    {["geo_points", "lanes"].map((k) => (<Card key={k} title={k === "lanes" ? "Sea lanes" : "Places"}>
      <textarea rows={14} className="mono" disabled={readOnly} aria-label={k} value={draft[k] ?? JSON.stringify(p[k], null, 1)} onChange={(e) => setDraft({ ...draft, [k]: e.target.value })} />
      <button type="button" disabled={readOnly} onClick={() => save(k)}>Save</button></Card>))}</>);
}

