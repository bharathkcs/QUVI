/** Packages: data helpers shared by the list and the package page (summaries per package, deadlines, category look). */
import { api } from "@/lib/api";
import type { IconName } from "../icons";
import type { BidsResponse, LevelingEnvelope, LevVendor, PackageRow, VendorRow } from "@/lib/models";
import type { PackageAnswer, Readiness } from "@/lib/types";

/** Bids are still sealed or being opened: there is no comparison yet (the API answers 404). */
export const NOT_COMPARED = new Set(["draft", "open", "sealed", "closing"]);

export type Hue = "iris" | "teal" | "violet" | "amber" | "sky" | "rose" | "green";

/** Each kind of equipment keeps one icon and one soft colour everywhere it appears. */
const CATEGORY_LOOK: [RegExp, IconName, Hue][] = [
  [/switch|panel|breaker|mv|lv/i, "zap", "iris"],
  [/transform/i, "gauge", "violet"],
  [/chill|hvac|cool|ahu|pump/i, "refresh", "teal"],
  [/gen|dg|ups|battery/i, "zap", "amber"],
  [/cable|tray|bus/i, "link", "sky"],
  [/fire|safety/i, "shield", "rose"],
];
export function categoryLook(category: string | null | undefined): { icon: IconName; hue: Hue } {
  const hit = CATEGORY_LOOK.find(([re]) => re.test(category || ""));
  return hit ? { icon: hit[1], hue: hit[2] } : { icon: "box", hue: "green" };
}

export type DeadlineBucket = "overdue" | "week" | "later" | "none";
export interface DeadlineInfo { days: number | null; bucket: DeadlineBucket }
const WEEK = 7;
const DAY_MS = 864e5;

export function deadlineInfo(d?: string | null, open = true): DeadlineInfo {
  if (!d) return { days: null, bucket: "none" };
  const days = Math.round((new Date(d).getTime() - Date.now()) / DAY_MS);
  if (!open) return { days, bucket: "later" };
  return { days, bucket: days < 0 ? "overdue" : days <= WEEK ? "week" : "later" };
}

export const isOpenStage = (status: string): boolean => NOT_COMPARED.has(status);

/** The four stages a package moves through, and which are done. */
export function stageSteps(status: string, bidsIn: number, checked: boolean, compared: boolean): [string, boolean][] {
  return [
    ["Suppliers invited", status !== "draft"],
    ["Bids received", bidsIn > 0],
    ["Suppliers checked", checked],
    ["Bids compared", compared],
    ["Supplier awarded", status === "awarded"],
  ];
}

/** What a package card needs beyond the package row itself. Every part is optional: a failed call leaves it empty. */
export interface PackageSummary {
  bidsIn: number; invited: number; awaited: string[]; vendors: VendorRow[];
  lowest: LevVendor | null; recommended: string | null; readiness: Readiness | null; answer: PackageAnswer | null;
  flags: number; comparable: number; lev: LevelingEnvelope | null;
}

const settle = <T,>(p: Promise<T>): Promise<T | null> => p.catch(() => null);

export function lowestOf(lev: LevelingEnvelope | null): LevVendor | null {
  const vs = (lev?.result.vendors || []).filter((v) => v.leveled_total != null);
  return vs.length ? vs.reduce((m, v) => ((v.leveled_total ?? Infinity) < (m.leveled_total ?? Infinity) ? v : m)) : null;
}

export const flagCount = (vs: VendorRow[]): number => vs.filter((v) => v.label === "HIGH_RISK" || v.label === "UNVERIFIED").length;

export async function loadSummary(p: PackageRow): Promise<PackageSummary> {
  const compared = !NOT_COMPARED.has(p.status);
  const [bids, vendors, lev, answer] = await Promise.all([
    settle(api<BidsResponse>(`/packages/${p.id}/bids`)), settle(api<VendorRow[]>(`/packages/${p.id}/vendors`)),
    compared ? settle(api<LevelingEnvelope>(`/packages/${p.id}/leveling`)) : Promise.resolve(null),
    compared ? settle(api<PackageAnswer>(`/packages/${p.id}/answer`)) : Promise.resolve(null),
  ]);
  const vs = vendors || [];
  return {
    bidsIn: bids?.bids.length ?? 0, invited: bids?.tracker.length ?? 0, awaited: bids?.not_yet_submitted ?? [], vendors: vs,
    lowest: lowestOf(lev), recommended: lev?.result.recommended?.vendor ?? null, readiness: answer?.award_readiness ?? null, answer,
    flags: flagCount(vs), comparable: (lev?.result.vendors || []).filter((v) => v.leveled_total != null).length, lev,
  };
}

export async function loadSummaries(ps: PackageRow[]): Promise<Record<string, PackageSummary>> {
  const got = await Promise.all(ps.map(async (p) => [p.id, await loadSummary(p)] as const));
  return Object.fromEntries(got);
}

/** First letters of a supplier name, for its avatar. */
export const initialsOf = (name: string): string =>
  name.replace(/\b(pvt|ltd|private|limited|inc|llc)\b\.?/gi, "").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w.charAt(0).toUpperCase()).join("") || "?";

const HUES: Hue[] = ["iris", "teal", "violet", "sky", "amber", "rose", "green"];
/** A stable soft colour per supplier name. */
export function hueOf(name: string): Hue {
  let h = 0;
  for (const ch of name) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return HUES[h % HUES.length];
}
