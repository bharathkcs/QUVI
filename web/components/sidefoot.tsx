"use client";
/** The bottom of the sidebar: the signed-in account (its menu, with Settings and Sign out, opens upwards). In the phone
 *  menu drawer it also carries search-or-ask, the project switcher and the tour, which sit in the top bar on desktop. */
import { useState } from "react";
import { Me, useApp } from "@/lib/app";
import { Icon } from "./icons";
import { NavItem, ProjectPick } from "./nav";
import { OmniBox } from "./omnibox";
import { AccountMenu, useMenuDismiss } from "./topbar";
import { TourButton } from "./tour";
import { Avatar } from "./ui";

interface SideFootProps { me: Me; nav: NavItem[]; canAsk: boolean; onTour: () => void; onPick?: () => void; full?: boolean }

export function SideFoot({ me, nav, canAsk, onTour, onPick, full }: SideFootProps) {
  const { t, feature } = useApp();
  const [open, setOpen] = useState(false);
  const ref = useMenuDismiss(open ? "account" : "", () => setOpen(false));
  return (
    <div className="sf">
      {full && canAsk && <div className="sf-search"><OmniBox nav={nav} /></div>}
      {full && <ProjectPick onPick={onPick} />}
      {full && feature("tour") && <TourButton onStart={onTour} />}
      <div className="sf-me" ref={ref}>
        <button type="button" className="sf-me-btn" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)} title={me.name}>
          <Avatar name={me.name} />
          <span className="sf-who"><b>{me.name}</b><span><i className="on-dot" aria-hidden="true" />{t("Signed in")}</span></span>
          <span className="sr-only">{t("Account menu")}</span><Icon name="chevronUp" size={14} />
        </button>
        {open && <AccountMenu me={me} close={() => setOpen(false)} />}
      </div>
    </div>);
}
