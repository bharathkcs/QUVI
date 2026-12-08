"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useDemoLoader } from "./demo";
import { useApp } from "@/lib/app";
import { Icon, NAV_ICON } from "./icons";

export const ROUTES: Record<string, string> = { home: "/", packages: "/packages/", inbox: "/inbox/", items: "/items/", alerts: "/alerts/", settings: "/settings/" };
/** Plain names for sections whose stored label is jargon. Home keeps its stored (translated) label. */
const LABELS: Record<string, string> = { packages: "Packages & bids", inbox: "Intake inbox", items: "Equipment tracker", alerts: "Alerts", settings: "Settings" };
const HINTS: Record<string, string> = {
  home: "What needs your attention today", packages: "Buy equipment: invite suppliers, compare bids, award",
  inbox: "Emails from suppliers: filed bids and the ones that need you",
  items: "When each item will arrive, and what is at risk", alerts: "Disruptions on your delivery routes", settings: "Profile, notifications and connections",
};
const GROUPS: [string, string[]][] = [["Work", ["home", "packages", "inbox", "items", "alerts"]]];
/** Shown under Packages & bids even when the saved menu (console) predates it. */
const IMPLIED: Record<string, string> = { inbox: "packages" };

export interface NavItem { key: string; label: string; visible?: boolean }

interface NavProps { nav: NavItem[]; active: (k: string) => boolean; counts: Record<string, number>; onNavigate?: () => void; withId?: boolean }

export function NavList({ nav, active, counts, onNavigate, withId }: NavProps) {
  const { t } = useApp();
  const byKey: Record<string, NavItem> = Object.fromEntries(nav.map((n) => [n.key, n]));
  for (const [k, parent] of Object.entries(IMPLIED)) if (!byKey[k] && byKey[parent]) byKey[k] = { key: k, label: LABELS[k] };
  return (
    <nav className="nav" id={withId ? "nav-items" : undefined} aria-label="Main navigation">
      {GROUPS.map(([g, ks]) => [g, ks.filter((k) => byKey[k])] as const).filter(([, ks]) => ks.length).map(([g, ks]) => (
        <div key={g}>
          <div className="side-label">{t(g)}</div>
          {ks.map((k) => (
            <Link key={k} href={ROUTES[k]} className={active(k) ? "active" : ""} aria-current={active(k) ? "page" : undefined}
              title={`${t(navLabel(byKey[k]))}: ${t(HINTS[k] || "")}`} onClick={onNavigate}>
              <Icon name={NAV_ICON[k] || "layers"} size={18} />
              <span className="lbl">{t(navLabel(byKey[k]))}</span>
              {(counts[k] || 0) > 0 && <span className="count"><span className="sr-only">{counts[k]} {t("waiting")}</span><span aria-hidden="true">{counts[k]}</span></span>}
            </Link>))}
        </div>))}
    </nav>
  );
}

export const navLabel = (n: NavItem): string => (n.key === "home" ? n.label : LABELS[n.key] || n.label);

const initials = (name: string): string => name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w.charAt(0).toUpperCase()).join("") || "P";

interface MenuProps { onPick: (id: string) => void; onNew: () => void; onSample: () => void; busy: boolean }

function SwitchMenu({ onPick, onNew, onSample, busy }: MenuProps) {
  const { project, projects, t, feature, me } = useApp();
  const canCreate = !me?.guest;            // the read-only demo cannot start or copy projects
  return (
    <div className="pswitch-menu" role="menu" aria-label={t("Projects")}>
      <div className="pm-label">{t("Your projects")}</div>
      {projects.map((p) => (
        <button key={p.id} type="button" role="menuitemradio" aria-checked={p.id === project?.id} className={`pm-item ${p.id === project?.id ? "on" : ""}`} onClick={() => onPick(p.id)}>
          <span className="pdot" aria-hidden="true">{initials(p.name)}</span>
          <span className="grow u-min0">{p.name}<span className="pm-sub">{t(p.is_demo ? "Sample project" : "Your project")}</span></span>
          {p.id === project?.id && <Icon name="check" size={15} />}
        </button>))}
      {canCreate && <>
      <div className="pm-sep" />
      <button type="button" role="menuitem" className="pm-item" id="pm-new" onClick={onNew}>
        <span className="ptile accent"><Icon name="plus" size={15} /></span>
        <span className="grow">{t("Start a new project")}<span className="pm-sub">{t("Upload your specs, schedule and procurement log")}</span></span></button>
      {feature("demo_project") && <button type="button" role="menuitem" className="pm-item" id="pm-sample" disabled={busy} onClick={onSample}>
        <span className="ptile teal"><Icon name="sparkles" size={15} /></span>
        <span className="grow">{t(busy ? "Opening the sample project…" : "Open a fresh sample project")}<span className="pm-sub">{t("A ready-made project to explore every feature")}</span></span></button>}
      </>}
    </div>);
}

/** The project switcher: every project, plus "start a new project" and "open a sample project", from any page. */
export function ProjectPick({ onPick }: { onPick?: () => void }) {
  const { project, selectProject, t } = useApp();
  const router = useRouter();
  const [open, setOpen] = useState(false);
  const { busy, load } = useDemoLoader();
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const off = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", off); document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", off); document.removeEventListener("keydown", esc); };
  }, [open]);
  const done = () => { setOpen(false); onPick?.(); };
  const name = project?.name || t("Choose a project");
  return (
    <div className="pswitch proj-pick" ref={ref}>
      <button type="button" className="pswitch-btn" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="pdot" aria-hidden="true">{initials(name)}</span><span className="pname"><span className="sr-only">{t("Project")}: </span>{name}</span><Icon name="chevronDown" size={14} /></button>
      {open && <SwitchMenu busy={!!busy}
        onPick={(id) => { selectProject(id); router.push("/"); done(); }}
        onNew={() => { router.push("/new/"); done(); }}
        onSample={async () => { await load("recorded"); done(); }} />}
    </div>
  );
}
