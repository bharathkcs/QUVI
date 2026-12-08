"use client";
/** Operator console. Top-level section tabs (Dashboard, AI, Oversight, Connections, Product, People, System) with
 *  sub-tabs under each. Hash routed (#visitors …) so the static export serves one page and older links keep working. */
import { ComponentType, FormEvent, useEffect, useState } from "react";
import { adminApi, AdminProvider } from "./common";
import type { AdminWho } from "@/lib/types";
import { Icon, IconName } from "../icons";
import { BrandLogo } from "../x";
import { Analytics, Audit, Maintenance } from "./activity";
import { Agents, Features, Models, Settings } from "./config";
import { Overview } from "./overview";
import { Colours } from "./colours";
import { Content, Templates } from "./content";
import { Announcements, People, Places, Projects, Users } from "./people";
import { AiPage } from "./ai";
import { SignIns } from "./signins";
import { AiControl } from "./ai-control";
import { GmailAdmin } from "./gmail";
import { GovernanceAdmin } from "./governance";
import { Admins } from "./admins";
import { Visitors } from "./visitors";
import { AiInteractions } from "./questions";
import { SystemHealth } from "./status";

type Page = [key: string, label: string, view: ComponentType];
interface Section { name: string; icon: IconName; hue: string; pages: Page[] }

/** The console menu. Page keys are the hash routes, so bookmarks such as #users and #health still open the same page. */
const SECTIONS: Section[] = [
  { name: "Dashboard", icon: "gauge", hue: "iris", pages: [["overview", "Overview", Overview]] },
  { name: "AI", icon: "sparkles", hue: "violet", pages: [["ai-questions", "AI interactions", AiInteractions], ["ai-control", "AI control", AiControl],
    ["ai", "AI usage & logs", AiPage], ["agents", "Agents", Agents], ["models", "ML models", Models]] },
  { name: "Oversight", icon: "shield", hue: "teal", pages: [["audit", "Activity log", Audit], ["governance", "Governance", GovernanceAdmin]] },
  { name: "Connections", icon: "link", hue: "sky", pages: [["gmail", "Gmail connect", GmailAdmin]] },
  { name: "Product", icon: "box", hue: "pink", pages: [["features", "Features", Features], ["content", "Content", Content], ["templates", "Templates", Templates],
    ["announcements", "Announcements", Announcements], ["colours", "Colours", Colours]] },
  { name: "People", icon: "users", hue: "amber", pages: [["users", "Accounts", Users], ["visitors", "Visitors", Visitors], ["people", "Live now", People],
    ["sign-ins", "Sign-ins & devices", SignIns], ["admins", "Admins", Admins]] },
  { name: "System", icon: "database", hue: "rose", pages: [["health", "System health", SystemHealth], ["analytics", "Usage analytics", Analytics],
    ["settings", "Rules and settings", Settings], ["places", "Places and routes", Places], ["projects", "Projects and data", Projects], ["maintenance", "Maintenance", Maintenance]] },
];
const DEFAULT_PAGE = "overview";

function locate(page: string): { section: Section; current: Page } {
  for (const section of SECTIONS) {
    const current = section.pages.find((p) => p[0] === page);
    if (current) return { section, current };
  }
  return { section: SECTIONS[0], current: SECTIONS[0].pages[0] };
}

function SectionTabs({ active }: { active: Section }) {
  return (<nav className="adm-tabs" aria-label="Console sections">{SECTIONS.map((s) => (
    <a key={s.name} href={`#${s.pages[0][0]}`} className={`adm-tab hue-${s.hue} ${s === active ? "on" : ""}`} aria-current={s === active ? "true" : undefined}>
      <span className="adm-tab-ic"><Icon name={s.icon} size={16} /></span>{s.name}</a>))}</nav>);
}

function SubTabs({ section, page }: { section: Section; page: string }) {
  if (section.pages.length < 2) return null;
  return (<nav className={`adm-subtabs hue-${section.hue}`} aria-label={`${section.name} pages`}>{section.pages.map(([k, label]) => (
    <a key={k} href={`#${k}`} className={k === page ? "on" : ""} aria-current={k === page ? "page" : undefined}>{label}</a>))}</nav>);
}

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
  const [page, setPage] = useState(DEFAULT_PAGE);
  useEffect(() => {
    document.title = "Console"; document.documentElement.lang = "en";
    const secret = location.pathname.replace(/\/+$/, "").split("/").length > 2;
    if (secret) history.replaceState(null, "", location.pathname.replace(/[^/]+\/?$/, "***"));   // keep the token out of history and screenshots
    const sync = () => setPage(location.hash.slice(1) || DEFAULT_PAGE);
    sync(); window.addEventListener("hashchange", sync);
    adminApi<AdminWho>("/whoami").then(setWho).catch(() => setWho(null));
    return () => window.removeEventListener("hashchange", sync);
  }, []);
  if (who === undefined) return <p className="muted admin-msg">Loading…</p>;
  if (who === null) return <h1 className="admin-msg">Page not found</h1>;
  const { section, current } = locate(page);
  const Current = current[2];
  return (
    <AdminProvider readOnly={!!who.read_only}>
      <div className="adm-shell">
        <header className="adm-top">
          <div className="adm-top-in">
            <a className="adm-brand" href="#overview" aria-label="QUVI admin console, overview"><BrandLogo kind="wordmark" /><span className="adm-brand-sub">Admin console</span></a>
            <span className="grow" />
            {who.read_only && <span className="chip warn">Read-only</span>}
            {who.name && <span className="adm-who"><span className="adm-who-av" aria-hidden="true">{who.name.slice(0, 1).toUpperCase()}</span>{who.name}</span>}
          </div>
          <div className="adm-top-in"><SectionTabs active={section} /></div>
        </header>
        <main id="main" className={`admin-main adm-body hue-${section.hue}`}>
          {who.name ? <><SubTabs section={section} page={current[0]} /><Current key={current[0]} /></> : <NameForm onDone={setWho} />}
        </main>
      </div>
    </AdminProvider>);
}
