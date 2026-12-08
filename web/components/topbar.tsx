"use client";
/** The top bar: the project switcher on the left, search-or-ask in the centre, and the tour, notifications and theme on
 *  the right (plus the menu button and logo on phones). The signed-in account (with Settings) is at the bottom of the sidebar. */
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { Me, Project, useApp, SIGN_OUT_EVENT } from "@/lib/app";
import { Bell, Inbox } from "./inbox";
import { Icon } from "./icons";
import { Avatar } from "./ui";
import { NavItem, ProjectPick } from "./nav";
import { OmniBox } from "./omnibox";
import { TourButton } from "./tour";

export type Menu = "" | "account" | "bell";

export function AccountMenu({ me, close }: { me: Me; close: () => void }) {
  const { t } = useApp();
  const signOut = async () => { window.dispatchEvent(new Event(SIGN_OUT_EVENT)); await api("/auth/logout", { method: "POST" }); location.href = "/"; // eslint-disable-line @next/next/no-location-assign-relative-destination -- full reload on sign-out; static export has no basePath
  };
  return (
    <div className="menu" role="menu">
      <div className="id"><Avatar name={me.name} lg /><div className="u-min0"><b>{me.name}</b><span>{me.email}</span></div></div>
      {me.is_admin && <a href="/admin/" className="menu-item" role="menuitem" onClick={close}><Icon name="shield" size={16} />{t("Admin console")}</a>}
      {!me.guest && <Link href="/settings/" className="menu-item" role="menuitem" onClick={close}><Icon name="settings" size={16} />{t("Settings")}</Link>}
      <div className="menu-sep" />
      <button className="menu-item danger-text" role="menuitem" onClick={signOut}><Icon name="logout" size={16} />{t(me.guest ? "Exit demo" : "Sign out")}</button>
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
export function useMenuDismiss(menu: Menu, close: () => void) {
  const headRef = useRef<HTMLElement & HTMLDivElement>(null);
  useEffect(() => {
    if (!menu) return;
    const off = (e: MouseEvent) => { if (headRef.current && !headRef.current.contains(e.target as Node)) close(); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    document.addEventListener("mousedown", off); document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", off); document.removeEventListener("keydown", esc); };
  }, [menu, close]);
  return headRef;
}

interface TopBarProps { project: Project | null; product: string; box: Inbox; onOpenNav: () => void; menu: Menu; setMenu: (m: Menu) => void;
  nav: NavItem[]; canAsk: boolean; onTour: () => void }

export function TopBar(p: TopBarProps) {
  const { t, feature } = useApp();
  const { menu, setMenu } = p;
  const headRef = useMenuDismiss(menu === "bell" ? "bell" : "", () => setMenu(""));
  return (
    <header className="topbar" ref={headRef}>
      <button className="icon only-mobile" onClick={p.onOpenNav} aria-label={t("Open menu")}><Icon name="menu" /></button>
      <Link href="/" className="brand only-mobile" aria-label={p.product}><span className="mark" aria-hidden="true" /><span className="name">{p.product}</span></Link>
      <div className="tb-left only-desktop"><ProjectPick /></div>
      <div className="tb-center">{p.canAsk && <OmniBox nav={p.nav} />}</div>
      <div className="tb-right">
        {feature("tour") && <span className="only-desktop"><TourButton onStart={p.onTour} /></span>}
        {p.project && <Bell box={p.box} open={menu === "bell"} setOpen={(v) => setMenu(v ? "bell" : "")} />}
        <ThemeButton />
      </div>
    </header>
  );
}
