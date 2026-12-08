/** Plain-language labels for the codes the backend uses (agent ids, run statuses, subjects, verdicts, file names).
 *  Nothing with an underscore or an internal id should reach the screen without passing through here. */

export type Tone = "ok" | "warn" | "bad" | "info" | "grey";

export interface AssistantInfo { name: string; does: string }

/** The nine agents, by their plain names (never the bare codes A1-A9 on screen). */
export const ASSISTANTS: Record<string, AssistantInfo> = {
  A1: { name: "Intake", does: "Reads incoming bid emails and files each one against the right package." },
  A2: { name: "Vendor trust", does: "Checks each supplier's registration, tax status and track record." },
  A3: { name: "Bid leveling", does: "Puts every bid on the same basis (adds missing freight, testing and other extras) and recommends a supplier." },
  A4: { name: "Submittal check", does: "Checks the supplier's documents against your specification, clause by clause." },
  A5: { name: "Lead time", does: "Estimates how long manufacturing will take, as a realistic range." },
  A6: { name: "Global watch", does: "Watches news, shipping and weather for disruptions on your delivery routes." },
  A7: { name: "Delivery risk", does: "Works out the chance each item arrives after the date you need it on site." },
  A8: { name: "Alternatives", does: "Finds other products that meet the spec when an item is at risk." },
  A9: { name: "Vendor discovery", does: "Finds possible suppliers in public sources, each with its source link. Off until the owner allows outbound searches." },
};

/** "A3_bid_leveling" or "A3" → "A3". */
export const agentCode = (agent: string | null | undefined): string => String(agent || "").split("_")[0].toUpperCase();
export const assistantName = (agent: string | null | undefined): string => ASSISTANTS[agentCode(agent)]?.name || humanize(agent);

/** snake_case / UPPER_CASE → "Sentence case". */
export function humanize(s: string | null | undefined): string {
  const v = String(s ?? "").replace(/[_]+/g, " ").replace(/\s+/g, " ").trim();
  if (!v) return "";
  const lower = v === v.toUpperCase() ? v.toLowerCase() : v;
  return lower.charAt(0).toUpperCase() + lower.slice(1);
}

const RUN_STATUS: Record<string, [string, Tone]> = {
  ok: ["Completed", "ok"], needs_human: ["Needs your review", "warn"], insufficient_data: ["Missing information", "grey"],
  failed: ["Failed", "bad"], error: ["Failed", "bad"], running: ["Running", "info"],
};
export const runStatus = (s: string): { label: string; tone: Tone } => {
  const [label, tone] = RUN_STATUS[s] || [humanize(s), "grey" as Tone];
  return { label, tone };
};

const AGENT_STATUS: Record<string, [string, Tone]> = {
  done: ["Up to date", "ok"], waiting_for_you: ["Waiting for you", "warn"], failed: ["Problem", "bad"], idle: ["Not needed yet", "grey"], paused: ["Paused", "grey"],
};
export const agentStatus = (s: string): { label: string; tone: Tone } => {
  const [label, tone] = AGENT_STATUS[s] || [humanize(s), "grey" as Tone];
  return { label, tone };
};

/** "item:CH-03" → "Item CH-03"; "vendor:Acme" → "Supplier Acme"; "package:SWG-01" → "Package SWG-01". */
export function subjectLabel(subject: string | null | undefined): string {
  const s = String(subject || "");
  const i = s.indexOf(":");
  if (i < 0) return s === "watch" ? "Delivery routes" : humanize(s);
  const kind = s.slice(0, i), id = s.slice(i + 1);
  const k = ({ item: "Item", package: "Package", vendor: "Supplier", watch: "Route" } as Record<string, string>)[kind] || humanize(kind);
  return `${k} ${id}`;
}

const PKG_STAGE: Record<string, [string, Tone, string]> = {
  draft: ["Draft", "grey", "Invite suppliers"],
  open: ["Collecting bids", "info", "Wait for bids"],
  sealed: ["Collecting bids", "info", "Wait for the deadline"],
  awaiting_award: ["Ready to award", "warn", "Review and award"],
  awarded: ["Awarded", "ok", "Track delivery"],
  cancelled: ["Cancelled", "grey", "No action"],
};
export const packageStage = (s: string): { label: string; tone: Tone; next: string } => {
  const [label, tone, next] = PKG_STAGE[s] || [humanize(s), "grey" as Tone, "Open"];
  return { label, tone, next };
};

const SUBMITTAL: Record<string, [string, Tone]> = {
  approved: ["Approved", "ok"], rejected: ["Revise and resubmit", "bad"], none: ["Not received", "grey"], pending: ["Under review", "info"],
  under_review: ["Under review", "info"], approved_as_noted: ["Approved with comments", "warn"],
  APPROVED: ["Approved", "ok"], REVISE_AND_RESUBMIT: ["Revise and resubmit", "bad"], APPROVED_AS_NOTED: ["Approved with comments", "warn"],
};
export const submittalState = (s: string | null | undefined): { label: string; tone: Tone } => {
  const [label, tone] = SUBMITTAL[String(s || "none")] || [humanize(s), "grey" as Tone];
  return { label, tone };
};

const VERDICT: Record<string, [string, Tone]> = {
  COMPLIES: ["Meets spec", "ok"], DEVIATES: ["Does not meet spec", "bad"], MISSING: ["Not stated", "warn"], NOT_STATED: ["Not stated", "warn"],
  NEEDS_REVIEW: ["Check manually", "warn"], UNCLEAR: ["Check manually", "warn"],
};
export const verdict = (s: string): { label: string; tone: Tone } => {
  const [label, tone] = VERDICT[s] || [humanize(s), "grey" as Tone];
  return { label, tone };
};

const TRUST: Record<string, [string, Tone]> = {
  VERIFIED: ["Verified", "ok"], HIGH_RISK: ["High risk", "bad"], UNVERIFIED: ["Not verified", "warn"], NOT_CHECKED: ["Not checked yet", "grey"],
};
export const trust = (s: string): { label: string; tone: Tone } => {
  const [label, tone] = TRUST[s] || [humanize(s), "grey" as Tone];
  return { label, tone };
};

const EVENT: Record<string, string> = {
  vendor_assessed: "Supplier checked", bids_leveled: "Bids compared", submittal_reviewed: "Supplier document checked",
  lead_time_updated: "Lead time updated", risk_updated: "Delivery risk updated", alternatives_found: "Alternatives found",
  award_confirmed: "Award confirmed", alert_raised: "Alert raised", bid_received: "Bid received",
};
export const eventLabel = (e: string): string => EVENT[e] || humanize(e);

const METHOD: Record<string, string> = {
  ml: "Prediction model trained on past orders", benchmark_prior: "Industry benchmark", rules: "Rules", vendor_quote: "Supplier's quote",
};
export const methodLabel = (m: string | null | undefined): string => METHOD[String(m || "")] || humanize(m);

/** "bid_vendor_B.pdf" → "Bid from Vendor B"; "spec_switchgear.pdf" → "Specification: switchgear". */
export function docName(filename: string | null | undefined): string {
  const base = String(filename || "").replace(/\.[a-z0-9]+$/i, "");
  const m = base.match(/^(bid|submittal|datasheet|spec|specification|offer|quote)[_\- ]+(.+)$/i);
  const pretty = (x: string) => x.replace(/[_\-]+/g, " ").replace(/\bvendor\b/gi, "Vendor").replace(/\s+/g, " ").trim();
  if (!m) return humanize(pretty(base)) || "Document";
  const kind = m[1].toLowerCase(), rest = pretty(m[2]);
  if (kind === "bid" || kind === "offer" || kind === "quote") return `Bid from ${rest}`;
  if (kind === "submittal") return `Supplier document from ${rest}`;
  if (kind === "datasheet") return `Datasheet: ${rest.replace(/\bsynthetic\b/i, "").trim()}`;
  return `Specification: ${rest}`;
}

export const confidenceWord = (c: number | null | undefined): { label: string; tone: Tone } =>
  c == null ? { label: "Unknown", tone: "grey" } : c >= 0.8 ? { label: "High", tone: "ok" } : c >= 0.5 ? { label: "Medium", tone: "warn" } : { label: "Low", tone: "bad" };

/** 2027-09-15 → "15 Sep 2027". */
export function niceDate(d: string | null | undefined, locale = "en-IN"): string {
  if (!d) return "Not set";
  const x = new Date(d.length === 10 ? `${d}T00:00:00` : d);
  return Number.isNaN(x.getTime()) ? String(d) : x.toLocaleDateString(locale, { day: "numeric", month: "short", year: "numeric" });
}

/** Days between two dates → "about 8 months" / "3 weeks" / "5 days". */
export function spanWords(days: number): string {
  const d = Math.round(Math.abs(days));
  if (d >= 60) return `about ${Math.round(d / 30.4)} months`;
  if (d >= 14) return `about ${Math.round(d / 7)} weeks`;
  return `${d} day${d === 1 ? "" : "s"}`;
}

export function agoWords(s: string | null | undefined): string {
  if (!s) return "Not yet";
  const m = Math.max(0, Math.round((Date.now() - new Date(s).getTime()) / 6e4));
  return m < 1 ? "just now" : m < 60 ? `${m} min ago` : m < 1440 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} d ago`;
}

export const severityWord = (s: number): { label: string; tone: Tone } =>
  s >= 8 ? { label: "Critical", tone: "bad" } : s >= 5 ? { label: "High", tone: "warn" } : { label: "Low", tone: "grey" };

const PLAIN: Record<string, string> = {
  benchmark_prior: "industry benchmark", ml: "prediction model", lead_time: "manufacturing time", ros: "date needed on site",
  required_on_site: "date needed on site", p50: "most likely", p10: "earliest likely", p90: "latest likely",
};
/** Cleans text written by the backend for people: "method benchmark_prior" → "method industry benchmark",
 *  any other snake_case word → spaced words. Leaves codes such as SWG-01 alone. */
export function plain(s: string | null | undefined): string {
  return String(s ?? "")
    .replace(/\bmethod (\w+)/g, (_, m: string) => `method: ${PLAIN[m] || m.replace(/_/g, " ")}`)
    .replace(/\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b/g, (w) => PLAIN[w] || w.replace(/_/g, " "))
    .replace(/\[S\d+\]/g, "");
}
