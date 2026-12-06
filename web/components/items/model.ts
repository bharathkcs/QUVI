/** Item journey model: how the item travels (mode), the stops on its route, the stages from order to site with their
 *  estimated dates, and where it most likely is today. Pure functions over the item API, no React. */
import type { AlertRow, ItemDetail, LeadTimeResult, RiskResult } from "@/lib/models";
import type { IconName } from "../icons";

/** Fields the item API returns beyond the shared ItemDetail shape. */
export interface ItemFull extends ItemDetail {
  ship_mode?: string | null; lane_code?: string | null; release_date?: string | null; install_days?: number | null;
}
type LeadTimeWithDates = LeadTimeResult & { dates?: { p10: string; p50: string; p90: string } };

export type Mode = "ship" | "plane" | "train" | "truck";
export const MODE_ICON: Record<Mode, IconName> = { ship: "ship", plane: "plane", train: "train", truck: "truck" };
export const MODE_LABEL: Record<Mode, string> = { ship: "By sea", plane: "By air", train: "By rail", truck: "By road" };

const DAY = 864e5;
const SEA_WORDS = /\b(port|strait|canal|sea|harbou?r|gulf|ocean|bay)\b/i;

/** The main transport mode: the item's ship mode when set, else read from the route names. */
export function modeOf(it: Pick<ItemFull, "ship_mode" | "route" | "lane_code">): Mode {
  const m = String(it.ship_mode || "").toLowerCase();
  if (/air|plane|flight/.test(m)) return "plane";
  if (/rail|train/.test(m)) return "train";
  if (/sea|ocean|ship|vessel/.test(m)) return "ship";
  if (/road|truck/.test(m)) return "truck";
  const text = `${(it.route || []).join(" ")} ${it.lane_code || ""}`;
  if (/\bair(port)?\b/i.test(text)) return "plane";
  if (/\brail\b/i.test(text)) return "train";
  return SEA_WORDS.test(text) ? "ship" : "truck";
}

export interface Stop { name: string; kind: "origin" | "port" | "waypoint" | "site"; alert?: AlertRow }

/** Origin, every point on the route, then the site; consecutive duplicates removed; alerts matched to the stop they name. */
export function stopsOf(it: Pick<ItemFull, "origin_city" | "route" | "alerts">, siteLabel: string): Stop[] {
  const names = ([it.origin_city, ...(it.route || [])].filter(Boolean) as string[]).filter((s, i, a) => i === 0 || s !== a[i - 1]);
  if (!names.length) return [];
  if (!/\bsite\b/i.test(names[names.length - 1])) names.push(siteLabel);
  const open = (it.alerts || []).filter((a) => a.status !== "handled");
  return names.map((name, i) => {
    const kind: Stop["kind"] = i === 0 ? "origin" : i === names.length - 1 ? "site" : /\bport\b/i.test(name) ? "port" : "waypoint";
    const key = name.toLowerCase().replace(/\b(port of|port|strait of|strait|canal|site|harbou?r)\b/g, " ").replace(/\s+/g, " ").trim();
    const alert = key.length > 2 ? open.find((a) => String(a.message || "").toLowerCase().includes(key)) : undefined;
    return { name, kind, alert };
  });
}

/** The leg mode from one stop to the next: the last leg from a port to site goes by road. */
export const legMode = (from: Stop, to: Stop, main: Mode): Mode => (main !== "truck" && to.kind === "site" && from.kind === "port" ? "truck" : main);

export type StageKey = "ordered" | "manufacturing" | "testing" | "dispatched" | "transit" | "customs" | "delivered";
export interface Stage { key: StageKey; label: string; date: Date | null; icon: IconName; hint: string }

const addDays = (d: Date, n: number) => new Date(d.getTime() + n * DAY);
const parse = (s?: string | null): Date | null => { if (!s) return null; const d = new Date(s.length === 10 ? `${s}T00:00:00` : s); return Number.isNaN(d.getTime()) ? null : d; };

interface Anchors { release: Date | null; made: Date | null; arrival: Date | null }

/** The dates the stages hang on: order release, manufacturing done (lead-time estimate) and arrival on site (risk estimate). */
function anchors(it: ItemFull, rk: RiskResult | null): Anchors {
  const lt = it.lead_time?.result as LeadTimeWithDates | undefined;
  const release = parse(it.release_date) || parse(lt?.release_date);
  const made = parse(lt?.dates?.p50) || (release && lt?.weeks ? addDays(release, lt.weeks.p50 * 7)
    : release && it.quoted_lead_time_weeks ? addDays(release, it.quoted_lead_time_weeks * 7) : null);
  const arrival = parse(rk?.arrival.p50) || (made ? addDays(made, 30) : null);
  return { release, made, arrival };
}

/** The stages from order to site with their most likely dates (null when the app has no basis for a date yet). */
export function stagesOf(it: ItemFull, rk: RiskResult | null, mode: Mode): Stage[] {
  const { release, made, arrival } = anchors(it, rk);
  const international = mode === "ship" || mode === "plane";
  const transitStart = made ? addDays(made, 3) : null;
  const customs = international && arrival ? addDays(arrival, -7) : null;
  const all: (Stage | null)[] = [
    { key: "ordered", label: "Ordered", date: release, icon: "file", hint: "Purchase order released to the supplier" },
    { key: "manufacturing", label: "Manufacturing", date: release ? addDays(release, 7) : null, icon: "factory", hint: "Being built at the supplier's factory" },
    { key: "testing", label: "Factory test", date: made ? addDays(made, -14) : null, icon: "checkCircle", hint: "Factory acceptance test before shipping" },
    { key: "dispatched", label: "Dispatched", date: made, icon: "box", hint: "Packed and handed to the carrier" },
    { key: "transit", label: "In transit", date: transitStart, icon: MODE_ICON[mode], hint: MODE_LABEL[mode] },
    international ? { key: "customs", label: "Customs", date: customs, icon: "shield", hint: "Import clearance at the port of entry" } : null,
    { key: "delivered", label: "Delivered to site", date: arrival, icon: "pin", hint: "Arrives where it is installed" },
  ];
  return all.filter((s): s is Stage => s !== null);
}

/** Index of the stage the item is most likely in today (-1 before the order is released). */
export function currentStage(stages: Stage[], now = new Date()): number {
  let cur = -1;
  stages.forEach((s, i) => { if (s.date && s.date.getTime() <= now.getTime()) cur = i; });
  return cur;
}

/** How far along the route the item most likely is today, 0 (at origin) to 1 (on site). */
export function routeProgress(stages: Stage[], now = new Date()): number {
  const start = stages.find((s) => s.key === "transit")?.date, end = stages.find((s) => s.key === "delivered")?.date;
  if (!start || !end || end <= start) return 0;
  return Math.max(0, Math.min(1, (now.getTime() - start.getTime()) / (end.getTime() - start.getTime())));
}

/** Overall progress from order to site, 0..1, for the compact track in lists. */
export function overallProgress(stages: Stage[], now = new Date()): number {
  const first = stages[0]?.date, last = stages[stages.length - 1]?.date;
  if (!first || !last || last <= first) return 0;
  return Math.max(0, Math.min(1, (now.getTime() - first.getTime()) / (last.getTime() - first.getTime())));
}

export const daysBetween = (a: Date | string, b: Date | string): number =>
  Math.round(((typeof b === "string" ? parse(b)?.getTime() ?? 0 : b.getTime()) - (typeof a === "string" ? parse(a)?.getTime() ?? 0 : a.getTime())) / DAY);

/** The item's delivery-risk result when its estimate is ready, else null. */
export const riskOf = (it: ItemDetail): RiskResult | null => (it.risk?.status === "ok" ? it.risk.result : null);

export type Tone = "bad" | "warn" | "ok" | "grey";
export const riskTone = (p: number | null | undefined): Tone => (p == null ? "grey" : p >= 0.6 ? "bad" : p >= 0.3 ? "warn" : "ok");
