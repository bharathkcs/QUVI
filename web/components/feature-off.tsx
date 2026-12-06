"use client";
/** Shown in place of a page whose module an administrator has switched off (console > Features). */
import Link from "next/link";
import { ReactNode } from "react";
import { useApp } from "@/lib/app";
import { Empty } from "./ui";

export function FeatureOff() {
  const { t } = useApp();
  return (
    <div className="card"><Empty icon="lock" tone="grey" title={t("This feature is turned off by your administrator")}
      hint={t("Ask your administrator if you need it.")} action={<Link className="btn sm ghost" href="/">{t("Go to Home")}</Link>} /></div>);
}

/** Renders the page only when its module is on; otherwise the friendly "turned off" card. */
export function FeatureGate({ flag, children }: { flag: string; children: ReactNode }) {
  const { feature } = useApp();
  return feature(flag) ? <>{children}</> : <FeatureOff />;
}
