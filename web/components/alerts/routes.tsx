"use client";
/** Route watch: every item's delivery route as a line of stops, with the stops that have an open disruption lit up in the
 *  colour of its severity, so you can see at a glance which shipments run through trouble. */
import Link from "next/link";
import { useApp } from "@/lib/app";
import type { ItemRow, WorldEvent } from "@/lib/models";
import { Icon } from "../icons";
import { headline as headlineOf, SEV_LABEL, sevBand, ShownAlert } from "./model";

interface Hot { sev: number; label: string }

/** Worst open severity per stop name (from alert locations and world events) and per item code. */
function hotSpots(alerts: ShownAlert[], events: WorldEvent[], items: ItemRow[]) {
  const routeOf = new Map(items.map((i) => [i.code, [i.origin_city, ...(i.route || [])].filter((x): x is string => !!x)]));
  const stop = new Map<string, Hot>();
  const item = new Map<string, number>();
  const put = (k: string | undefined | null, h: Hot) => { if (!k) return; const key = k.toLowerCase(); if ((stop.get(key)?.sev ?? 0) < h.sev) stop.set(key, h); };
  for (const e of events) if (e.status !== "resolved") put(e.location, { sev: e.severity_final, label: e.location });
  for (const a of alerts.filter((x) => x.status === "open")) {
    put(a.scenario?.location || a.event?.location, { sev: a.severity, label: a.scenario?.title || a.event?.location || "" });
    const text = `${a.message} ${a.scenario?.title ?? ""}`.toLowerCase();
    for (const c of a.affected_items || []) {
      item.set(c, Math.max(item.get(c) ?? 0, a.severity));
      for (const stopName of routeOf.get(c) ?? []) if (stopName.length > 3 && text.includes(stopName.toLowerCase())) put(stopName, { sev: a.severity, label: headlineOf(a) });
    }
  }
  return { stop, item };
}

function Lane({ it, stop, worst, href }: { it: ItemRow; stop: Map<string, Hot>; worst: number; href?: string }) {
  const { t } = useApp();
  const route = [it.origin_city, ...(it.route || []).filter((x) => x !== it.origin_city)].filter((x): x is string => !!x);
  const band = worst ? sevBand(worst) : "";
  return (
    <li className={`rw-lane ${band ? `hot ${band}` : ""}`}>
      <div className="rw-code">{href ? <Link href={href}>{it.code}</Link> : it.code}<span className="small muted block">{it.name}</span></div>
      <ol className="rw-stops" aria-label={`${t("Route of")} ${it.code}`}>
        {route.map((s, i) => { const h = stop.get(s.toLowerCase()); const b = h ? sevBand(h.sev) : "";
          return <li key={`${s}-${i}`} className={`rw-stop ${b}`} title={h ? `${t(SEV_LABEL[sevBand(h.sev)])}: ${h.label}` : s}>
            <span className="rw-dot" aria-hidden="true">{h && <Icon name="alert" size={10} />}</span><span className="rw-name">{s}</span>
            {h && <span className="sr-only">{t(SEV_LABEL[sevBand(h.sev)])} {t("disruption")}</span>}</li>; })}
      </ol>
      <div className="rw-state">{worst ? <span className={`al-tag ${band}`}>{t("At risk")}</span> : <span className="al-tag ok"><Icon name="check" size={11} />{t("Clear")}</span>}</div>
    </li>);
}

export function RouteWatch({ alerts, events, items, itemId }: { alerts: ShownAlert[]; events: WorldEvent[]; items: ItemRow[]; itemId: Record<string, string> }) {
  const { t } = useApp();
  const { stop, item } = hotSpots(alerts, events, items);
  const routed = items.filter((i) => (i.route || []).length > 0 || i.origin_city);
  if (!routed.length) return null;
  const hit = routed.filter((i) => item.has(i.code)).length;
  return (
    <section className="card rw" aria-labelledby="rw-h">
      <div className="rw-head">
        <span className="ptile teal"><Icon name="route" size={16} /></span>
        <div className="grow"><h2 id="rw-h">{t("Route watch")}</h2>
          <p className="small muted">{hit ? `${hit} ${t("of")} ${routed.length} ${t("shipments pass through an open disruption")}` : t("No open disruption on any shipment route")}</p></div>
        <span className="rw-legend small muted"><i className="lg-dot critical" />{t("Critical")}<i className="lg-dot high" />{t("High")}<i className="lg-dot medium" />{t("Medium")}<i className="lg-dot clear" />{t("Clear")}</span>
      </div>
      <ul className="rw-lanes">{routed.map((it) => <Lane key={it.id} it={it} stop={stop} worst={item.get(it.code) ?? 0} href={itemId[it.code] ? `/item/?id=${itemId[it.code]}` : undefined} />)}</ul>
    </section>);
}
