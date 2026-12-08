"use client";
/** The app frame: sidebar (folds to icons; a drawer on phones) with search, project, tour and the signed-in account at its
 *  bottom; a slim top bar with only Settings, notifications and theme; and an error boundary around every page. */
import dynamic from "next/dynamic";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Component, ErrorInfo, ReactNode, useEffect, useMemo, useState } from "react";
import { beacon } from "@/lib/api";
import { cfgText, Me, useApp } from "@/lib/app";
import { useStoredString } from "@/lib/hooks";
import { useAssistant } from "./assistant";
import { Icon } from "./icons";
import { useInbox } from "./inbox";
import { NavItem, NavList, navLabel, ROUTES } from "./nav";
import { SideFoot } from "./sidefoot";
import { TopBar } from "./topbar";
import { useTour } from "./tour";
import { Empty } from "./ui";
import { BudgetBanner, GuestBanner, MobileBar } from "./chrome";
import { GuestLock } from "./guest-lock";
import { BrandLogo, BRAND, DetailScope } from "./x";

const TourOverlay = dynamic(() => import("./tour-overlay").then((m) => m.TourOverlay), { ssr: false });
const NoProject = dynamic(() => import("./welcome").then((m) => m.NoProject), { ssr: false });
const Welcome = dynamic(() => import("./welcome").then((m) => m.Welcome), { ssr: false });

interface BoundaryProps { children: ReactNode; title: string; body: string; retry: string }

/** Catches a crash in one page so the frame (and the way out) keeps working. */
class PageBoundary extends Component<BoundaryProps, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(error: Error, info: ErrorInfo) { beacon("ui_error", { message: String(error?.message || error).slice(0, 200), where: (info.componentStack || "").slice(0, 200) }); }
  render() {
    if (!this.state.failed) return this.props.children;
    return (
      <div className="card badbox"><Empty icon="alert" tone="bad" title={this.props.title} hint={this.props.body}
        action={<button onClick={() => location.reload()}><Icon name="refresh" size={16} />{this.props.retry}</button>} /></div>);
  }
}


/** Menu entries that an administrator can switch off (console > Features), with the flag that controls each. */
const MODULE_FLAGS: Record<string, string> = { packages: "packages", items: "items", alerts: "global_watch" };

/** The nav entries the config asks for, limited to routes this app has. */
function useNav(): NavItem[] {
  const { rc, feature } = useApp();
  return useMemo(() => {
    const raw = ((rc["ui.nav"] as NavItem[]) || []).filter((n) => n.visible !== false);
    const out = raw.filter((n) => n.key in ROUTES && (!(n.key in MODULE_FLAGS) || feature(MODULE_FLAGS[n.key])));
    if (!out.some((n) => n.key === "home")) out.unshift({ key: "home", label: "Home" });
    return out;
  }, [rc, feature]);
}

const isActive = (path: string, k: string): boolean => (k === "home" ? path === "/" : path.startsWith(ROUTES[k]?.replace(/\/$/, "") || "~") ||
  (k === "packages" && path.startsWith("/package")) || (k === "items" && path.startsWith("/item")));

interface FootProps { me: Me; canAsk: boolean; onTour: () => void }
interface SideProps extends FootProps { nav: NavItem[]; active: (k: string) => boolean; counts: Record<string, number>; mini: boolean; toggleMini: () => void }

function SideBar({ nav, active, counts, mini, toggleMini, me, canAsk, onTour }: SideProps) {
  const { t } = useApp();
  const label = t(mini ? "Expand menu" : "Collapse menu");
  return (
    <aside className="side" aria-label={t("Sidebar")}><div className="side-in">
      <div className="side-brand">
        <Link href="/" className="brand" title={t(BRAND.promise)}><BrandLogo kind="wordmark" /><BrandLogo kind="icon" /></Link>
        <button className="icon" onClick={toggleMini} aria-label={label} aria-expanded={!mini} title={label}>
          <Icon name={mini ? "chevronsRight" : "chevronsLeft"} size={16} /></button>
      </div>
      <NavList nav={nav} active={active} counts={counts} withId />
      <SideFoot me={me} nav={nav} canAsk={canAsk && !mini} onTour={onTour} />
    </div></aside>
  );
}

interface DrawerProps extends FootProps { nav: NavItem[]; active: (k: string) => boolean; counts: Record<string, number>; close: () => void }

function NavDrawer({ nav, active, counts, close, me, canAsk, onTour }: DrawerProps) {
  const { t } = useApp();
  return (
    <>
      <div className="scrim" onClick={close} aria-hidden="true" />
      <div className="navdrawer" role="dialog" aria-modal="true" aria-label={t("Menu")} onKeyDown={(e) => e.key === "Escape" && close()}>
        <div className="brand"><BrandLogo kind="wordmark" /><span className="grow" />
          <button className="icon" autoFocus onClick={close} aria-label={t("Close menu")}><Icon name="close" /></button></div>
        <NavList nav={nav} active={active} counts={counts} onNavigate={close} />
        <SideFoot me={me} nav={nav} canAsk={canAsk} onTour={() => { close(); onTour(); }} onPick={close} full />
      </div>
    </>
  );
}

/** Menu state that closes itself whenever the route changes (adjusted during render, not in an effect). */
function useShellMenus(path: string) {
  const [menu, setMenu] = useState<"" | "account" | "bell">("");
  const [navOpen, setNavOpen] = useState(false);
  const [seen, setSeen] = useState(path);
  if (seen !== path) { setSeen(path); setNavOpen(false); setMenu(""); }
  return { menu, setMenu, navOpen, setNavOpen };
}

interface FrameProps { me: Me; children: ReactNode; requireProject: boolean; crumb?: string }

function ShellFrame({ me, children, requireProject, crumb }: FrameProps) {
  const { t, project, rc, feature } = useApp();
  const assistant = useAssistant();
  const path = usePathname();
  const { menu, setMenu, navOpen, setNavOpen } = useShellMenus(path);
  const [miniRaw, setMiniRaw] = useStoredString("pd_nav_mini");
  const mini = miniRaw === "1";
  const box = useInbox();
  const tour = useTour();
  const nav = useNav();
  const counts = { home: box.decisions.length, alerts: box.alerts.length };
  useEffect(() => { beacon("page_view"); }, [path]);
  const active = (k: string) => isActive(path, k);
  const here = nav.find((n) => active(n.key));
  const product = t(cfgText(rc, "content.product_name", "QUVI"));
  const pageTitle = crumb || (here ? t(navLabel(here)) : "");
  useEffect(() => { document.title = pageTitle ? `${pageTitle} · ${product}` : product; }, [pageTitle, product]);
  const canAsk = feature("ask_why") && !!project;
  return (
    <div className={`shell ${mini ? "mini" : ""} ${assistant.open && canAsk ? "with-assistant" : ""}`}>
      <a href="#main" className="skip">{t("Skip to content")}</a>
      <SideBar nav={nav} active={active} counts={counts} mini={mini} toggleMini={() => setMiniRaw(mini ? "0" : "1")} me={me} canAsk={canAsk} onTour={tour.start} />
      <TopBar project={project} product={product} box={box} onOpenNav={() => setNavOpen(true)} menu={menu} setMenu={setMenu} nav={nav} canAsk={canAsk} onTour={tour.start} />
      {navOpen && <NavDrawer nav={nav} active={active} counts={counts} close={() => setNavOpen(false)} me={me} canAsk={canAsk} onTour={tour.start} />}
      <div className="content">
        <GuestBanner />
        {me.guest && <GuestLock />}
        <BudgetBanner />
        <main id="main" tabIndex={-1}>
          <div className="page" key={path}>
            <PageBoundary title={t("This page hit a problem.")} body={t("The rest of the app still works. Reload to try again.")} retry={t("Reload")}>
              <DetailScope><section id="view" aria-live="polite">{requireProject && !project ? <NoProject /> : children}</section></DetailScope>
            </PageBoundary>
          </div>
        </main>
      </div>
      <MobileBar />
      {canAsk && <button type="button" id="ai-fab" className={`ai-fab ${assistant.open ? "on" : ""}`} onClick={assistant.show}
        aria-label={t("Ask AI about this page or project")} title={t("Ask AI")}><span className="ai-orb"><Icon name="sparkles" size={16} /></span>AI</button>}
      {tour.step != null && <TourOverlay step={tour.step} go={tour.go} close={tour.close} />}
    </div>
  );
}

export function Shell({ children, requireProject = true, crumb }: { children: ReactNode; requireProject?: boolean; crumb?: string }) {
  const { me } = useApp();
  if (me === undefined) return <div className="page"><div className="sk sk-48 u-mb-16" /><div className="sk sk-300" /></div>;
  if (me === null) return <Welcome />;
  return <ShellFrame me={me} requireProject={requireProject} crumb={crumb}>{children}</ShellFrame>;
}
