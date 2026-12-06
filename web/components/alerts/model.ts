/** Alerts: shared types and plain-language helpers for the alerts page and the "create your own" scenario form. */
import type { IconName } from "../icons";
import type { AlertRow, ItemRow, WorldEvent } from "@/lib/models";

/** Estimated effect of a custom scenario on one item (from its latest delivery-risk result, shifted by the extra days). */
export interface ScenarioImpact {
  code: string; name: string; required_on_site: string | null; estimated: boolean; note?: string;
  p_late_now?: number | null; p_late_after?: number; arrival_p50_now?: string | null; arrival_p50_after?: string; days_late_p50_after?: number;
}
export type ScenarioKind = "alert" | "what_if";
export interface ScenarioDetail {
  kind: ScenarioKind; title: string; description: string; location: string; category: string; severity: number; extra_days: number;
  affected_items: string[]; notes: string; created_by: string; impact: ScenarioImpact[];
}
/** `GET/POST /projects/{id}/alerts/custom`: a normal alert plus the details the person typed in. */
export interface CustomAlert extends AlertRow { origin: "custom"; scenario: ScenarioDetail | null }
/** An alert as the page shows it: feed alerts and custom ones in one list. */
export interface ShownAlert extends AlertRow { scenario?: ScenarioDetail | null; custom: boolean }

export interface AlertsData { alerts: ShownAlert[]; events: WorldEvent[]; items: ItemRow[]; itemId: Record<string, string> }

export const CATEGORIES: { key: string; label: string; icon: IconName }[] = [
  { key: "port", label: "Port or canal closure", icon: "ship" },
  { key: "weather", label: "Storm or weather", icon: "globe" },
  { key: "conflict", label: "Conflict or security", icon: "alert" },
  { key: "strike", label: "Strike or labour", icon: "users" },
  { key: "customs", label: "Customs or paperwork", icon: "file" },
  { key: "supplier", label: "Supplier or factory problem", icon: "factory" },
  { key: "transport", label: "Truck, rail or air delay", icon: "truck" },
  { key: "other", label: "Something else", icon: "flag" },
];
export const categoryOf = (k?: string | null) => CATEGORIES.find((c) => c.key === k) ?? null;

/** "Severity 10: Strait of Hormuz closed …" → "Strait of Hormuz closed …". */
export const cleanMsg = (m: string): string => String(m || "").replace(/^Severity \d+:\s*/i, "");

/** The headline of an alert: its own title for custom ones, else the first sentence of the feed message. */
export function headline(a: ShownAlert): string {
  if (a.scenario?.title) return a.scenario.title;
  const m = cleanMsg(a.message);
  const cut = m.search(/\.\s+(Affects|Expected)\b/);
  return cut > 0 ? m.slice(0, cut) : m;
}

/** "Expected extra 21-60 days" from a feed message, or the typed extra days. */
export function extraDays(a: ShownAlert): string | null {
  if (a.scenario) return a.scenario.extra_days ? `${a.scenario.extra_days}` : null;
  const m = /Expected extra (\d+(?:\s*-\s*\d+)?) days/i.exec(a.message);
  return m ? m[1].replace(/\s+/g, "") : null;
}

export type SevBand = "critical" | "high" | "medium" | "low";
export const sevBand = (s: number): SevBand => (s >= 8 ? "critical" : s >= 6 ? "high" : s >= 4 ? "medium" : "low");
export const SEV_LABEL: Record<SevBand, string> = { critical: "Critical", high: "High", medium: "Medium", low: "Low" };

export const STATUS_LABEL: Record<string, string> = { open: "Needs action", snoozed: "Reminder set", handled: "Handled", resolved: "All clear" };
export const statusLabel = (s: string): string => STATUS_LABEL[s] || "Handled";

export const pctText = (p?: number | null): string => (p == null ? "" : `${Math.round(p * 100)}%`);

/** Where an alert happens: the typed location for your own alerts, else the world event's place. */
export const whereOf = (a: ShownAlert): string => a.scenario?.location || a.event?.location || "";

/** Upper end of the expected extra delay in days ("21-60" → 60), or 0 when not estimated. */
export function delayDays(a: ShownAlert): number {
  const d = extraDays(a);
  if (!d) return 0;
  const nums = d.split("-").map(Number).filter((n) => Number.isFinite(n));
  return nums.length ? Math.max(...nums) : 0;
}
