import type { IconName } from "./icons";
import { ASK_SAMPLES } from "./assistant-rules";

export interface Faq { q: string; a: string[] }
export interface PageGuide { title: string; icon: IconName; about: string; faq: Faq[]; suggestions: (s?: string) => string[] }

const GUIDES: Record<string, PageGuide> = {
  home: {
    title: "Home", icon: "home",
    about: "Your starting point. It shows the decisions waiting for you, alerts on your delivery routes, and equipment that may arrive late.",
    faq: [
      { q: "How do I use this page?", a: ["Work through “Needs your attention” from the top. The most urgent work is listed first.",
        "Select Review to open a decision. Nothing is awarded until you confirm it.", "The Delivery outlook shows which equipment may arrive after the date you need it on site."] },
      { q: "What do the numbers at the top mean?",
        a: ["Each box counts one kind of work: decisions waiting for you, open route alerts, equipment likely to be late, and packages awarded.", "Select a box to open the full list behind it."] },
    ],
    suggestions: () => [...ASK_SAMPLES, "What is the delivery risk for SWG-01?"],
  },
  packages: {
    title: "Packages & bids", icon: "package",
    about: "A package is one thing you are buying, for example MV switchgear. For each package you invite suppliers, compare their bids fairly and choose who wins.",
    faq: [
      { q: "How do I use this page?", a: ["Each row is one package. The Stage column tells you where it is: collecting bids, ready to award or awarded.",
        "Select a row to see a short summary, or Open to go to the full package.", "Use New package to start buying something new."] },
      { q: "What does “Ready to award” mean?", a: ["Bids have been opened and compared. The app has recommended a supplier and is waiting for you to confirm or choose another."] },
    ],
    suggestions: () => ASK_SAMPLES,
  },
  package: {
    title: "Package", icon: "scale",
    about: "Everything about this package: the recommended supplier, a like-for-like comparison of every bid, supplier checks, invitations and questions.",
    faq: [
      { q: "How do I award this package?", a: ["Read the recommendation at the top, then check the comparison table.",
        "Select Confirm award to accept the recommendation.", "To choose a different supplier, pick it from the list and type a reason. Your name and reason are recorded."] },
      { q: "What is the “true price”?", a: ["The price the supplier quoted, plus anything they left out (for example freight or site testing), so every bid is compared on the same basis.",
        "Select any figure in the table to see the exact line in the supplier's document."] },
      { q: "Can the AI award a contract on its own?", a: ["No. The app only recommends. An award happens only when a person confirms it, and the decision is recorded with their name."] },
    ],
    suggestions: (s) => [...ASK_SAMPLES, `What are the warranty terms for ${s || "each vendor"}?`],
  },
  items: {
    title: "Equipment tracker", icon: "truck",
    about: "Every long-lead item you are buying, with the date you need it on site, how likely it is to arrive late, and where the supplier's documents stand.",
    faq: [
      { q: "How do I use this page?", a: ["Items most likely to be late are listed first.",
        "Select a row to see why, or Open for the full picture and what you can do about it.", "Use the filters to narrow the list by status, supplier or document state."] },
      { q: "How is “chance of being late” worked out?", a: ["The app combines the manufacturing time range, the shipping route and any open alerts, and simulates thousands of possible outcomes.",
        "It reports how often the item arrives after your required-on-site date."] },
    ],
    suggestions: () => ["What is the delivery risk for SWG-01?", "Why does the SWG-01 submittal need to be resubmitted?"],
  },
  item: {
    title: "Equipment item", icon: "truck",
    about: "One item: when it is likely to arrive, why, what you can do to bring it forward, and whether the supplier's documents meet your specification.",
    faq: [
      { q: "How do I use this page?", a: ["The top box gives the verdict: on track, at risk or likely late, and by how much.",
        "Under “What you can do”, tick actions to see how much each one would help.", "Supplier documents shows which spec clauses are met and which are not."] },
      { q: "What does “Revise and resubmit” mean?",
        a: ["The supplier's document does not meet some clauses of your specification. They need to correct it and send it again, which usually adds a few weeks."] },
    ],
    suggestions: (s) => [`What is the delivery risk for ${s || "this item"}?`, `Why does the ${s || "item"} submittal need to be resubmitted?`],
  },
  alerts: {
    title: "Alerts", icon: "alert",
    about: "Disruptions on your delivery routes (port closures, storms, conflicts) that could delay your equipment, ranked by how serious they are.",
    faq: [
      { q: "How do I use this page?", a: ["Open alerts are listed first, most serious at the top.",
        "Select an alert to see the sources and affected items.", "Mark as handled once you have acted, or snooze it for 4 hours."] },
      { q: "What does severity mean?", a: ["A score from 1 to 10. 8 or above is critical. A single news source is capped lower until it is confirmed by a second one."] },
    ],
    suggestions: () => ["Which items are affected by the Strait of Hormuz closure?", "What is the delivery risk for TX-02?"],
  },
  governance: {
    title: "AI governance", icon: "shield",
    about: "How AI is used in this project: what it is allowed to do, the safeguards around it, a full audit trail, and live safety tests.",
    faq: [
      { q: "How does the AI avoid making things up?", a: ["Every fact in an answer must come from a document or saved result in this project.",
        "Each fact is checked against the source text. Anything that cannot be checked is removed.",
          "If nothing can be checked, the assistant says it could not find the answer instead of guessing."] },
      { q: "Can the AI change data or award contracts?",
        a: ["No. The assistant can only read. Awards and other decisions need a person to confirm them, and the decision is recorded with their name."] },
      { q: "What happens to hidden instructions inside supplier documents?",
        a: ["Supplier files are scanned for text aimed at the AI (for example “ignore previous instructions”). That text is flagged, shown to you and ignored."] },
    ],
    suggestions: () => ASK_SAMPLES,
  },
  settings: {
    title: "Settings", icon: "settings",
    about: "Your profile, how the app looks, which alerts you receive and how, connections to your mailbox, and project data.",
    faq: [{ q: "How do I change the language?", a: ["Open Profile, choose a language and select Save changes."] },
      { q: "How do I get fewer alerts?", a: ["Open Notifications and raise “Alert me from severity”. You can also set quiet hours."] }],
    suggestions: () => ASK_SAMPLES,
  },
};

export function guideFor(path: string): { key: string; g: PageGuide } {
  const key = path === "/" ? "home" : path.startsWith("/packages") ? "packages" : path.startsWith("/package") ? "package"
    : path.startsWith("/items") ? "items" : path.startsWith("/item") ? "item" : path.startsWith("/alerts") ? "alerts"
    : path.startsWith("/governance") || path.startsWith("/agents") || path.startsWith("/activity") ? "governance" : path.startsWith("/settings") ? "settings" : "home";
  return { key, g: GUIDES[key] };
}
