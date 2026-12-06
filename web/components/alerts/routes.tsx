"use client";
/** Route watch as a corridor table: one row per shipment. Its journey is the chain of named stops with the disrupted
 *  stop highlighted in the colour of its severity; the chokepoint is named in a chip ("Strait of Hormuz · Critical"), next to the delay it could add, the date needed on
 *  site and the next step. Shipments at risk come first; the table pages when there are many. */
import Link from "next/link";
import { useMemo, useState } from "react";
import { useApp } from "@/lib/app";
import type { ItemRow, WorldEvent } from "@/lib/models";
import { Icon } from "../icons";
import { Seg, usePaged } from "../table";
import { useNiceDate } from "../ui";
import { Section } from "../x";
import { delayDays, headline, SEV_LABEL, sevBand, ShownAlert, whereOf } from "./model";

interface Lane { it: ItemRow; stops: string[]; hit: number; sev: number; place: string; days: number; alerts: number }

const stopsOf = (it: ItemRow): string[] =>
  [it.origin_city, ...(it.route || []).filter((x) => x !== it.origin_city)].filter((x): x is string => !!x);

const MIN_NAME = 4;

/** Index of the stop a place refers to ("Strait of Hormuz" ↔ "Hormuz"), else -1. */
function stopIndex(lower: string[], place: string, text = ""): number {
  const p = place.toLowerCase();
  const byPlace = p ? lower.findIndex((s) => s.length >= MIN_NAME && (p.includes(s) || s.includes(p))) : -1;
  return byPlace >= 0 ? byPlace : text ? lower.findIndex((s) => s.length >= MIN_NAME && text.includes(s)) : -1;
}

/** One shipment's exposure: its worst open alert (or, failing that, an active world event on one of its stops). */
function laneOf(it: ItemRow, open: ShownAlert[], events: WorldEvent[]): Lane {
  const stops = stopsOf(it);
  const lower = stops.map((s) => s.toLowerCase());
  const mine = open.filter((a) => (a.affected_items || []).includes(it.code));
  const worst = mine.reduce<ShownAlert | null>((w, a) => (!w || a.severity > w.severity ? a : w), null);
  const base = { it, stops, alerts: mine.length, days: Math.max(0, ...mine.map(delayDays)) };
  if (worst) {
    const hit = stopIndex(lower, whereOf(worst), `${worst.message} ${worst.scenario?.title ?? ""}`.toLowerCase());
    return { ...base, hit, sev: worst.severity, place: whereOf(worst) || (hit >= 0 ? stops[hit] : headline(worst)) };
  }
  const ev = events.filter((e) => e.status !== "resolved").map((e) => ({ e, i: stopIndex(lower, e.location) })).filter((x) => x.i >= 0)
    .sort((a, b) => b.e.severity_final - a.e.severity_final)[0];
  return ev ? { ...base, hit: ev.i, sev: ev.e.severity_final, place: ev.e.location } : { ...base, hit: -1, sev: 0, place: "" };
}

/** The route as a chain of named stops: origin, every stop, then site. The disrupted stop is a coloured warning chip;
 *  legs already behind it are solid, legs after it are dashed (the shipment still has to pass it). */
type Stop = { name: string; i: number } | { more: string[]; i: number };

/** Keeps origin, the disrupted stop and the site; folds the stops between them into "+N". */
function foldStops(stops: string[], hit: number): Stop[] {
  const keep = new Set([0, stops.length - 1, hit].filter((i) => i >= 0));
  const out: Stop[] = [];
  let run: string[] = [];
  stops.forEach((name, i) => {
    if (!keep.has(i)) { run = [...run, name]; return; }
    if (run.length) out.push({ more: run, i: i - 0.5 });
    run = [];
    out.push({ name, i });
  });
  return out;
}

function Journey({ l }: { l: Lane }) {
  const { t } = useApp();
  const band = l.sev ? sevBand(l.sev) : "";
  const stops = l.stops.length && /site/i.test(l.stops[l.stops.length - 1]) ? l.stops : [...l.stops, t("Site")];
  const last = stops.length - 1;
  const after = (i: number) => (l.hit >= 0 && i > l.hit ? "after" : "");
  return (
    <ol className="cw-path" aria-label={`${t("Route of")} ${l.it.code}: ${stops.join(" → ")}`}>
      {foldStops(stops, l.hit).map((st) => {
        if ("more" in st) return <li key={`m-${st.i}`} className={`cw-stop more ${after(st.i)}`}><span className="cw-chip" title={st.more.join(" → ")}>+{st.more.length}</span></li>;
        const { name, i } = st;
        const hot = i === l.hit;
        const kind = hot ? `hot ${band}` : i === 0 ? "start" : i === last ? "end" : "";
        return (
          <li key={`${name}-${i}`} className={`cw-stop ${kind} ${after(i)}`}>
            <span className="cw-chip" title={hot ? `${name}: ${band ? t(SEV_LABEL[band]) : ""} ${t("disruption")}` : name}>
              {hot ? <Icon name="alert" size={11} strokeWidth={2.4} /> : i === 0 ? <Icon name="pin" size={11} /> : i === last ? <Icon name="flag" size={11} /> : <i className="cw-node" aria-hidden="true" />}
              {name}</span>
          </li>); })}
    </ol>);
}

function Choke({ l }: { l: Lane }) {
  const { t } = useApp();
  if (!l.sev) return <span className="cw-clear"><span className="ic"><Icon name="check" size={11} strokeWidth={2.6} /></span>{t("Clear")}</span>;
  const band = sevBand(l.sev);
  return (
    <span className={`cw-choke ${band}`} title={l.place}>
      <span className="ic"><Icon name="alert" size={11} strokeWidth={2.4} /></span><b>{l.place}</b><span className="cw-sep">·</span>{t(SEV_LABEL[band])}
    </span>);
}

function LaneRow({ l, href }: { l: Lane; href?: string }) {
  const { t } = useApp();
  const nice = useNiceDate();
  const risk = l.sev > 0;
  return (
    <tr className={risk ? "cw-risk" : ""}>
      <td className="cw-code">{href ? <Link href={href}>{l.it.code}</Link> : <b>{l.it.code}</b>}<span className="small muted block">{l.it.name}</span></td>
      <td className="cw-jr-cell"><Journey l={l} /></td>
      <td><Choke l={l} /></td>
      <td className="num">{l.days ? <b>+{l.days} {t("days")}</b> : <span className="muted">{risk && l.alerts ? t("Not estimated") : t("None")}</span>}</td>
      <td className="nowrap">{l.it.required_on_site ? nice(l.it.required_on_site) : <span className="muted">{t("Not set")}</span>}</td>
      <td className="num">{href && (risk
        ? <Link className="btn sm" href={`${href}#alternatives`} title={t("Find another route")}><Icon name="route" size={13} />{t("Reroute")}</Link>
        : <Link className="btn ghost sm" href={href}>{t("Open")}</Link>)}</td>
    </tr>);
}

type Show = "risk" | "all";

export function RouteWatch({ alerts, events, items, itemId }: { alerts: ShownAlert[]; events: WorldEvent[]; items: ItemRow[]; itemId: Record<string, string> }) {
  const { t } = useApp();
  const lanes = useMemo(() => {
    const open = alerts.filter((a) => a.status === "open");
    return items.filter((i) => (i.route || []).length > 0 || i.origin_city).map((it) => laneOf(it, open, events))
      .sort((a, b) => b.sev - a.sev || b.days - a.days || a.it.code.localeCompare(b.it.code));
  }, [alerts, events, items]);
  const atRisk = lanes.filter((l) => l.sev > 0).length;
  const [show, setShow] = useState<Show>(atRisk ? "risk" : "all");
  const rows = show === "risk" ? lanes.filter((l) => l.sev > 0) : lanes;
  const { slice, pager } = usePaged(rows, 5, "shipments", show);
  if (!lanes.length) return null;
  return (
    <Section title={t("Route watch")} total={lanes.length} className="cw"
      extra={<>
        <span className="small muted cw-sum">{atRisk ? `${atRisk} ${t("of")} ${lanes.length} ${t("shipments pass through a disruption")}` : t("No disruption on any shipment route")}</span>
        <Seg label={t("Show")} value={show} onChange={setShow} items={[{ key: "risk", label: t("At risk"), count: atRisk }, { key: "all", label: t("All"), count: lanes.length }]} />
      </>}>
      {rows.length ? <>
        <div className="tablewrap" tabIndex={0}>
          <table className="dt cw-table">
            <thead><tr><th>{t("Equipment")}</th><th>{t("Journey")}</th><th>{t("Chokepoint")}</th>
              <th className="num">{t("Delay exposure")}</th><th>{t("Needed on site")}</th><th className="num"><span className="sr-only">{t("Next step")}</span></th></tr></thead>
            <tbody>{slice.map((l) => <LaneRow key={l.it.id} l={l} href={itemId[l.it.code] ? `/item/?id=${itemId[l.it.code]}` : undefined} />)}</tbody>
          </table>
        </div>
        {pager}
      </> : <p className="cw-none small"><Icon name="checkCircle" size={14} />{t("No shipment passes through an open disruption.")}</p>}
    </Section>);
}
