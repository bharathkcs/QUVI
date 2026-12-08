"use client";
/** Page chrome shown on every signed-in page: the AI budget banner and the mobile bottom bar. */
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useApp } from "@/lib/app";
import type { AiModels } from "@/lib/models";
import { useAssistant } from "./assistant";
import { Icon, IconName } from "./icons";

// ------------------------------------------------------------------ AI budget banner (80% warning, 100% rules-only)
/** Read-only demo notice for guests, with the way to a real account. */
export function GuestBanner() {
  const { t, me } = useApp();
  if (!me?.guest) return null;
  const exit = async () => { await api("/auth/logout", { method: "POST" }).catch(() => undefined); location.href = "/"; }; // eslint-disable-line @next/next/no-location-assign-relative-destination -- full reload back to the landing page
  return (
    <div className="banner warn" role="status" id="guest-banner">
      <Icon name="eye" size={15} />
      <span>{t("You are exploring a read-only demo of the sample project. Asking the assistant, uploads and changes need a free account.")}</span>
      <button type="button" className="link" onClick={exit}>{t("Create an account")}</button>
    </div>);
}

export function BudgetBanner() {
  const { t, me } = useApp();
  const [st, setSt] = useState<AiModels | null>(null);
  useEffect(() => { if (me) api<AiModels>("/settings/models").then(setSt).catch(() => setSt(null)); }, [me]);
  if (!st || !st.budget_usd || st.budget_state === "ok") return null;
  const over = st.budget_state === "exhausted";
  return (
    <div className={`banner ${over ? "bad" : "warn"}`} role="status" id="budget-banner">
      <Icon name="gauge" size={15} />
      {over ? t("This month's AI budget is used up. The app now runs on rules only until the 1st; nothing stops working.")
        : t("AI spend has passed 80% of this month's budget.")} (USD {st.spent_usd_month} / {st.budget_usd})</div>);
}

// ------------------------------------------------------------------ mobile bottom bar (<= 860 px)
const BAR: [string, string, IconName][] = [["Home", "/", "home"], ["Packages", "/packages/", "package"], ["Equipment", "/items/", "truck"], ["Alerts", "/alerts/", "alert"]];
export function MobileBar() {
  const { t } = useApp();
  const path = usePathname();
  const assistant = useAssistant();
  return (
    <nav className="bottombar" aria-label={t("Quick navigation")}>
      {BAR.map(([label, href, icon]) => (
        <Link key={href} href={href} className={(href === "/" ? path === "/" : path.startsWith(href.replace(/\/$/, ""))) ? "active" : ""}>
          <Icon name={icon} size={20} />{t(label)}</Link>))}
      <button type="button" className={assistant.open ? "active" : ""} onClick={() => (assistant.open ? assistant.hide() : assistant.show())}><Icon name="sparkles" size={20} />{t("Ask")}</button>
    </nav>);
}
