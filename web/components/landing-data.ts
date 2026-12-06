/** Plain-words copy for the public landing page. Agent names match the app: never the A1..A8 codes. */
import type { IconName } from "./icons";

export interface AgentCard { name: string; icon: IconName; text: string }
export const AGENTS: AgentCard[] = [
  { name: "Intake", icon: "upload", text: "Reads each bid, quote and datasheet, even scans, and pulls out the prices, terms and dates." },
  { name: "Vendor trust", icon: "shield", text: "Checks the vendor against registries and watch lists, and says plainly what could not be checked." },
  { name: "Bid leveling", icon: "scale", text: "Puts every bid on the same footing, finds gaps and hidden extras, and ranks them." },
  { name: "Submittal check", icon: "checkCircle", text: "Compares a submitted datasheet with the spec, clause by clause, and flags every mismatch." },
  { name: "Lead time", icon: "clock", text: "Estimates when equipment will really arrive, with a range instead of a single hopeful date." },
  { name: "Global watch", icon: "globe", text: "Keeps an eye on ports, strikes, weather and sanctions that could hit your orders." },
  { name: "Delivery risk", icon: "truck", text: "Scores every item against the site schedule and shows which ones will be late first." },
  { name: "Alternatives", icon: "layers", text: "Suggests equivalent products when something is late or fails, with the trade-offs spelled out." },
  { name: "Ask", icon: "ask", text: "Answers questions about your project in plain language, every claim linked to a page and line." },
];

export interface Step { title: string; text: string; icon: IconName }
export const STEPS: Step[] = [
  { title: "Add your documents", text: "Upload specs, bids and the procurement log, or start from the sample project.", icon: "upload" },
  { title: "The agents read and check", text: "Nine specialists extract, compare and score, and write down their reasons.", icon: "agents" },
  { title: "You see the answer", text: "A clear award recommendation, the risks behind it and the sources for every number.", icon: "target" },
  { title: "A person decides", text: "Nothing is awarded or sent without your approval. Every decision is kept on record.", icon: "users" },
];

export const BENEFITS = [
  { title: "Hours back on every package", text: "Bid leveling that took a day of spreadsheets is ready when the last bid arrives." },
  { title: "Fewer expensive surprises", text: "Late deliveries, missing scope and risky vendors are flagged before the order is placed." },
  { title: "Answers you can verify", text: "Every figure points to a document, page and line. If it is not in the documents, the assistant says so." },
];

export const TRUST = [
  { title: "Runs with the AI switched off", text: "The default mode uses rules only. Nothing is sent to an outside AI provider unless you approve it." },
  { title: "People decide", text: "The assistant can read and explain but never changes anything. Awards need a named approver." },
  { title: "Tamper-evident record", text: "Every decision is written to a hash-chained log you can verify at any time." },
  { title: "Hidden text is screened", text: "Instructions hidden in a PDF to fool an AI are found and ignored before anything is read." },
];

export const FAQ = [
  { q: "Do I need an AI key to try it?", a: "No. The sample project runs on rules alone and nothing leaves your machine." },
  { q: "What do I need to sign up?", a: "An email and a password or PIN of at least 4 characters. A name is optional." },
  { q: "Can it make awards for me?", a: "No. It recommends and explains. A person approves every award." },
  { q: "Can I try it before uploading my own files?", a: "Yes. The sample project opens instantly with bids, suppliers, equipment and route alerts to explore." },
  { q: "Which languages are supported?", a: "English, Tamil and Hindi in the app." },
];

export const SAMPLE_ROWS = [
  { vendor: "Vendor A", price: "INR 1.92 Cr", days: "112 days", tone: "ok", note: "Recommended" },
  { vendor: "Vendor B", price: "INR 1.88 Cr", days: "168 days", tone: "warn", note: "Late vs. site date" },
  { vendor: "Vendor C", price: "INR 2.05 Cr", days: "98 days", tone: "bad", note: "Datasheet mismatch" },
];
