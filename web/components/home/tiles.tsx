"use client";
/** Three compact signals in the home header: packages ready to award, equipment likely late and open route alerts.
 *  Each shows the share as a thin bar ("1 of 4 likely late"), so the number has context, and opens the list behind it. */
import Link from "next/link";
import { useApp } from "@/lib/app";
import { Icon, IconName } from "../icons";
import type { Hue } from "../packages/pkg-data";

/** The module flag (console > Features) behind each signal: a switched-off module's signal is not shown. */
const SIGNAL_FLAG: Record<string, string> = { pk: "packages", late: "items", alerts: "global_watch" };

interface Signal { key: string; icon: IconName; hue: Hue; title: string; part: number; whole: number; text: string; href: string }
export interface TileData { packages: number; ready: number; late: number; items: number; alerts: number; critical: number }

export function HomeTiles(d: TileData) {
  const { t, feature } = useApp();
  const all: Signal[] = [
    { key: "pk", icon: "award", hue: "iris", title: t("Packages"), part: d.ready, whole: d.packages, href: "/packages/?stage=ready",
      text: d.packages ? `${d.ready} ${t("of")} ${d.packages} ${t("ready to award")}` : t("No packages yet") },
    { key: "late", icon: "truck", hue: "rose", title: t("Equipment"), part: d.late, whole: d.items, href: "/items/?risk=late",
      text: d.items ? `${d.late} ${t("of")} ${d.items} ${t("likely late")}` : t("No equipment yet") },
    { key: "alerts", icon: "globe", hue: "violet", title: t("Routes"), part: d.critical, whole: d.alerts, href: "/alerts/",
      text: d.alerts ? `${d.alerts} ${t(d.alerts === 1 ? "open alert" : "open alerts")}${d.critical ? ` · ${d.critical} ${t("critical")}` : ""}` : t("All routes clear") },
  ];
  const sig = all.filter((s) => feature(SIGNAL_FLAG[s.key]));
  if (!sig.length) return null;
  return (
    <ul className="hm-sig" aria-label={t("Project at a glance")}>
      {sig.map((s) => (
        <li key={s.key}><Link href={s.href} className={`hue-${s.hue}`}>
          <span className="hm-sig-ic"><Icon name={s.icon} size={15} /></span>
          <span className="u-min0"><small>{s.title}</small><b>{s.text}</b>
            <span className="hm-sig-bar" aria-hidden="true"><i style={{ width: `${s.whole ? Math.max(4, (s.part / s.whole) * 100) : 0}%` }} /></span></span>
          <Icon name="arrowRight" size={13} className="hm-sig-go" />
        </Link></li>))}
    </ul>);
}
