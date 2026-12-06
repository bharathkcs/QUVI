"use client";
/** Home header card: a short greeting and today's summary with the main action, beside three compact signals. */
import Link from "next/link";
import { useApp } from "@/lib/app";
import { Icon } from "../icons";
import { HomeTiles, TileData } from "./tiles";

const MORNING_END = 12, AFTERNOON_END = 17;

function greeting(t: (k: string) => string, name?: string): string {
  const h = new Date().getHours();
  const hello = t(h < MORNING_END ? "Good morning" : h < AFTERNOON_END ? "Good afternoon" : "Good evening");
  const first = (name || "").trim().split(/\s+/)[0];
  return first ? `${hello}, ${first}` : hello;
}

export function HomeHero({ needs, stats }: { needs: number; stats: TileData }) {
  const { t, me, project, locale, feature } = useApp();
  const today = new Date().toLocaleDateString(locale, { weekday: "long", day: "numeric", month: "long" });
  return (
    <header className="hm-top hm-top2">
      <div className="hm-hello">
        <p className="hm-date"><Icon name="calendar" size={13} />{today}{project?.name ? ` · ${project.name}` : ""}</p>
        <h1>{greeting(t, me?.name)}</h1>
        <p className="hm-sum">{needs ? <><b>{needs}</b> {t(needs === 1 ? "thing needs your attention today." : "things need your attention today.")}</> : t("You're all caught up today.")}</p>
        {feature("packages") && <Link className="btn sm" href="/packages/?new=1"><Icon name="plus" size={14} />{t("New package")}</Link>}
      </div>
      <HomeTiles {...stats} />
    </header>);
}
