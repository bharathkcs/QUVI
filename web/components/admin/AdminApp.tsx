"use client";
/** Operator console (ported from the old frontend/admin.html). Hash routed so the static export serves one page. */
import { ComponentType, FormEvent, useEffect, useState } from "react";
import { adminApi, AdminProvider } from "./common";
import type { AdminWho } from "@/lib/types";
import { Analytics, Audit, Health, Maintenance } from "./activity";
import { Agents, Features, Models, Overview, Settings } from "./config";
import { Content, Templates } from "./content";
import { Announcements, People, Places, Projects, Users } from "./people";

const PAGES: [string, string, ComponentType][] = [
  ["overview", "Overview", Overview], ["agents", "Agents", Agents], ["features", "Features", Features], ["settings", "Rules and settings", Settings],
  ["content", "Content (languages)", Content], ["templates", "Templates", Templates], ["announcements", "Announcements", Announcements],
  ["places", "Places and routes", Places], ["models", "ML models", Models], ["users", "Users", Users], ["projects", "Projects and data", Projects],
  ["analytics", "Usage analytics", Analytics], ["people", "People and live now", People], ["audit", "Activity and audit", Audit],
  ["health", "System health", Health], ["maintenance", "Maintenance", Maintenance],
];

function NameForm({ onDone }: { onDone: (who: AdminWho) => void }) {
  const [err, setErr] = useState("");
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    try { onDone(await adminApi<AdminWho>("/session/name", { method: "POST", body: { name: new FormData(e.currentTarget).get("n") } })); }
    catch (er) { setErr(er instanceof Error ? er.message : String(er)); }
  };
  return (<form className="card admin-name" onSubmit={submit}><h1>Your name</h1><p className="muted">Recorded on every change you make.</p>
    <input name="n" required minLength={2} aria-label="Your name" autoFocus /><div className="err" role="alert">{err}</div><button>Continue</button></form>);
}

export function AdminApp() {
  const [who, setWho] = useState<AdminWho | null | undefined>(undefined);
  const [page, setPage] = useState("overview");
  useEffect(() => {
    document.title = "Console"; document.documentElement.lang = "en";
    const secret = location.pathname.replace(/\/+$/, "").split("/").length > 2;
    if (secret) history.replaceState(null, "", location.pathname.replace(/[^/]+\/?$/, "***"));   // keep the token out of history and screenshots
    const sync = () => setPage(location.hash.slice(1) || "overview");
    sync(); window.addEventListener("hashchange", sync);
    adminApi<AdminWho>("/whoami").then(setWho).catch(() => setWho(null));
    return () => window.removeEventListener("hashchange", sync);
  }, []);
  if (who === undefined) return <p className="muted admin-msg">Loading…</p>;
  if (who === null) return <h1 className="admin-msg">Page not found</h1>;
  const Current = (PAGES.find((p) => p[0] === page) || PAGES[0])[2];
  return (
    <AdminProvider readOnly={!!who.read_only}>
      <div className="admin-shell">
        <aside className="admin-nav" aria-label="Console navigation"><div className="admin-brand"><span className="logo" aria-hidden="true">C</span>Console</div>
          <nav>{PAGES.map(([k, label]) => <a key={k} href={`#${k}`} aria-current={page === k ? "page" : undefined} className={page === k ? "active" : ""}>{label}</a>)}</nav>
          <p className="small muted admin-who">{who.name || ""}{who.read_only ? " · read-only" : ""}</p></aside>
        <main id="main" className="admin-main">{who.name ? <Current key={page} /> : <NameForm onDone={setWho} />}</main>
      </div>
    </AdminProvider>);
}
