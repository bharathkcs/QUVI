"use client";
/** The top bar: project and page crumb, search-or-ask, assistant, tour, notifications, theme and the account menu. */
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { Me, Project, useApp, SIGN_OUT_EVENT } from "@/lib/app";
import { Bell, Inbox } from "./inbox";
import { Icon } from "./icons";
import { NavItem, ProjectPick } from "./nav";
import { OmniBox } from "./omnibox";
import { TourButton } from "./tour";
import { Avatar } from "./ui";

type Menu = "" | "account" | "bell";

function AccountMenu({ me, close }: { me: Me; close: () => void }) {
  const { t } = useApp();
  const signOut = async () => { window.dispatchEvent(new Event(SIGN_OUT_EVENT)); await api("/auth/logout", { method: "POST" }); location.href = "/"; // eslint-disable-line @next/next/no-location-assign-relative-destination -- full reload on sign-out; static export has no basePath
  };
  return (
    <div className="menu" role="menu">
      <div className="id"><Avatar name={me.name} lg /><div className="u-min0"><b>{me.name}</b><span>{me.email}</span></div></div>
      <Link href="/settings/" className="menu-item" role="menuitem" onClick={close}><Icon name="settings" size={16} />{t("Settings")}</Link>
      <Link href="/governance/" className="menu-item" role="menuitem" onClick={close}><Icon name="shield" size={16} />{t("AI governance")}</Link>
      <div className="menu-sep" />
      <button className="menu-item danger-text" role="menuitem" onClick={signOut}><Icon name="logout" size={16} />{t("Sign out")}</button>
    </div>
  );
}

function ThemeButton() {
  const { t, setMe } = useApp();
  const [, redraw] = useState(0);
  const dark = typeof document !== "undefined" && document.documentElement.dataset.theme === "dark";
  const toggle = async () => {
    const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    redraw((n) => n + 1);
    try { setMe(await api("/me", { method: "PATCH", body: { theme: next } })); } catch { /* the page keeps the local choice */ }
  };
  return (
    <button className="icon" onClick={toggle} aria-label={t(dark ? "Switch to light theme" : "Switch to dark theme")} title={t(dark ? "Light theme" : "Dark theme")}>
      <Icon name={dark ? "sun" : "moon"} /></button>
  );
}

/** Closes the open menu on Escape or a click outside the header. */
function useMenuDismiss(menu: Menu, close: () => void) {
  const headRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (!menu) return;
    const off = (e: MouseEvent) => { if (headRef.current && !headRef.current.contains(e.target as Node)) close(); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    document.addEventListener("mousedown", off); document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", off); document.removeEventListener("keydown", esc); };
  }, [menu, close]);
  return headRef;
}

function AccountButton({ me, open, onClick }: { me: Me; open: boolean; onClick: () => void }) {
  const { t } = useApp();
  return (
    <button className="me" aria-haspopup="menu" aria-expanded={open} onClick={onClick}>
      <Avatar name={me.name} /><span className="who"><b>{me.name.split(" ")[0]}</b><span><i className="on-dot" aria-hidden="true" />{t("Signed in")}</span></span>
      <span className="sr-only">{t("Account menu")}</span><Icon name="chevronDown" size={14} /></button>
  );
}

interface TopBarProps {
  me: Me; project: Project | null; product: string; pageTitle: string; nav: NavItem[]; box: Inbox; canAsk: boolean;
  assistant: { open: boolean; show: () => void; hide: () => void }; onTour: () => void; onOpenNav: () => void;
  menu: Menu; setMenu: (m: Menu) => void;
}

export function TopBar(p: TopBarProps) {
  const { t } = useApp();
  const { menu, setMenu } = p;
  const headRef = useMenuDismiss(menu, () => setMenu(""));
  return (
    <header className="topbar" ref={headRef}>
      <button className="icon only-mobile" onClick={p.onOpenNav} aria-label={t("Open menu")}><Icon name="menu" /></button>
      <Link href="/" className="brand only-mobile" aria-label={p.product}><span className="mark" aria-hidden="true" /><span className="name">{p.product}</span></Link>
      <div className="crumbbar only-desktop">
        <ProjectPick />
        {p.pageTitle && <><span className="sep" aria-hidden="true">/</span><span className="here">{p.pageTitle}</span></>}
      </div>
      <div className="grow" />
      {p.canAsk && <OmniBox nav={p.nav} />}
      <div className="grow" />
      <TourButton onStart={p.onTour} />
      {p.project && <Bell box={p.box} open={menu === "bell"} setOpen={(v) => setMenu(v ? "bell" : "")} />}
      <ThemeButton />
      <AccountButton me={p.me} open={menu === "account"} onClick={() => setMenu(menu === "account" ? "" : "account")} />
      {menu === "account" && <AccountMenu me={p.me} close={() => setMenu("")} />}
    </header>
  );
}
