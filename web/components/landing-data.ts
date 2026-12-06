/** Plain-words copy for the public landing page. Agent names match the app: never the A1..A8 codes. */
import type { IconName } from "./icons";

/** Each card's icon gets its own small motion (see `.lp-mo-*` in landing.css). */
export type Motion = "drop" | "pulse" | "swing" | "pop" | "tick" | "spin" | "drive" | "stack" | "talk";
export interface AgentCard { name: string; icon: IconName; text: string; motion: Motion; tag: string }
export const AGENTS: AgentCard[] = [
  { name: "Intake", icon: "upload", motion: "drop", tag: "Reads", text: "Reads each bid, quote and datasheet, even scans, and pulls out the prices, terms and dates." },
  { name: "Vendor trust", icon: "shield", motion: "pulse", tag: "Checks", text: "Checks the vendor against registries and watch lists, and says plainly what could not be checked." },
  { name: "Bid leveling", icon: "scale", motion: "swing", tag: "Compares", text: "Puts every bid on the same footing, finds gaps and hidden extras, and ranks them." },
  { name: "Submittal check", icon: "checkCircle", motion: "pop", tag: "Matches", text: "Compares a submitted datasheet with the spec, clause by clause, and flags every mismatch." },
  { name: "Lead time", icon: "clock", motion: "tick", tag: "Estimates", text: "Estimates when equipment will really arrive, with a range instead of a single hopeful date." },
  { name: "Global watch", icon: "globe", motion: "spin", tag: "Watches", text: "Keeps an eye on ports, strikes, weather and sanctions that could hit your orders." },
  { name: "Delivery risk", icon: "truck", motion: "drive", tag: "Scores", text: "Scores every item against the site schedule and shows which ones will be late first." },
  { name: "Alternatives", icon: "layers", motion: "stack", tag: "Suggests", text: "Suggests equivalent products when something is late or fails, with the trade-offs spelled out." },
  { name: "Ask", icon: "ask", motion: "talk", tag: "Answers", text: "Answers questions about your project in plain language, every claim linked to a page and line." },
];

export interface Step { title: string; text: string; icon: IconName }
export const STEPS: Step[] = [
  { title: "Add your documents", text: "Upload specs, bids, datasheets and the procurement log. Scans and spreadsheets are fine.", icon: "upload" },
  { title: "The agents read and check", text: "Nine specialists extract, compare and score, and write down their reasons.", icon: "agents" },
  { title: "You see the answer", text: "A clear award recommendation, the risks behind it and the sources for every number.", icon: "target" },
  { title: "A person decides", text: "Nothing is awarded or sent without your approval. Every decision is kept on record.", icon: "users" },
];

export const FAQ = [
  { q: "Do I need an AI key to use it?", a: "No. The default mode runs on rules alone and nothing is sent to an outside AI provider." },
  { q: "What do I need to sign up?", a: "An email and a password or PIN of at least 4 characters. A name is optional." },
  { q: "Can it make awards for me?", a: "No. It recommends and explains. A person approves every award." },
  { q: "What documents can it read?", a: "Bids, quotes, datasheets, specifications, schedules and procurement logs, as PDF, scans or spreadsheets." },
  { q: "Which languages are supported?", a: "English, Tamil and Hindi in the app." },
];

/** The hero card's comparison: bar = share of the widest bar, for the animated price bars. */
export const HERO_ROWS = [
  { vendor: "Vendor A", price: "INR 1.92 Cr", days: "112 days", tone: "ok", note: "Recommended", bar: 78 },
  { vendor: "Vendor B", price: "INR 1.88 Cr", days: "168 days", tone: "warn", note: "Late vs. site date", bar: 100 },
  { vendor: "Vendor C", price: "INR 2.05 Cr", days: "98 days", tone: "bad", note: "Datasheet mismatch", bar: 64 },
];

/** Counted up when the strip scrolls into view: facts about the product, not measured results. */
export const STATS = [
  { n: 9, label: "specialist agents" },
  { n: 4, label: "steps from bids to award" },
  { n: 3, label: "languages in the app" },
  { n: 0, label: "awards without a person's approval" },
];
