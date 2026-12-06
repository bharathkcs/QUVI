/** Suggested questions for the assistant's empty state, per page and (on package and item pages) per tab. They name the
 *  package or item on screen and its suppliers when the page has passed them in, never made-up demo names. */

/** What the page on screen tells the assistant about itself (see `setSubject`). */
export interface SubjectFacts { title?: string; vendors?: string[] }
export interface SuggestCtx { subject?: string; title?: string; vendors: string[]; tab: string }

type ByTab = Record<string, string[]>;

const pick = (byTab: ByTab, tab: string, fallback: string): string[] => byTab[tab] ?? byTab[fallback];

function packageTabs(c: string, a?: string, b?: string): ByTab {
  const pair = a && b ? `How does ${a} compare with ${b} on price and delivery?` : `Compare the bids for ${c} side by side.`;
  const terms = a ? `What are the warranty and payment terms in ${a}'s bid?` : `What are the warranty terms in each bid for ${c}?`;
  const why = `Which supplier is recommended for ${c}, and why?`;
  return {
    overview: [`Summarise where ${c} stands.`, why, pair, `What should I do next on ${c}?`],
    compare: [why, pair, `What did each supplier leave out of their price for ${c}?`, `Which ${c} bid has the earliest delivery?`],
    bids: [`Which suppliers have not submitted a bid for ${c} yet?`, terms, pair, `Are any ${c} bids late or incomplete?`],
    invite: [`Who has opened the ${c} invitation but not bid yet?`, `Which invited suppliers have not responded on ${c}?`, `When is the bid deadline for ${c}?`, pair],
    questions: [`Which supplier questions on ${c} are still unanswered?`, `Summarise the clarifications shared with all suppliers for ${c}.`, terms, pair],
    files: [`What do the ${c} documents say about delivery dates?`, `Were hidden instructions found in any ${c} document?`, terms, `Summarise the technical deviations in the ${c} bids.`],
  };
}

export function packageQuestions({ subject, vendors, tab }: SuggestCtx): string[] {
  const [a, b] = vendors;
  return pick(packageTabs(subject || "this package", a, b), tab, "overview");
}

function itemTabs(c: string, v?: string): ByTab {
  return {
    overview: [`What is the delivery risk for ${c}?`, `Why might ${c} arrive late?`, `What can I do to bring ${c} forward?`,
      v ? `How reliable is ${v} on delivery dates?` : `Who is supplying ${c}?`],
    journey: [`Where is ${c} now on its route?`, `Which alerts affect the route of ${c}?`, `How long is the shipping leg for ${c}?`, `Is there a faster route for ${c}?`],
    schedule: [`How likely is ${c} to arrive after the date it is needed on site?`, `What drives the delay risk for ${c}?`,
      `How much float does ${c} have?`, `What happens if manufacturing of ${c} slips by two weeks?`],
    documents: [`Why does the ${c} submittal need to be resubmitted?`, `Which specification clauses does ${c} not meet?`,
      v ? `What did ${v} say about the open clauses on ${c}?` : `Which clauses are still open for ${c}?`, `How much delay could a resubmission add for ${c}?`],
    alternatives: [`What alternatives are there for ${c}?`, `Which alternative for ${c} saves the most time?`, `What would the alternatives for ${c} cost?`,
      `What are the risks of switching supplier for ${c}?`],
    history: [`What has changed on ${c} recently?`, `Summarise the history of ${c}.`, `When was the delivery risk for ${c} last updated?`, `What is the delivery risk for ${c}?`],
  };
}

export function itemQuestions({ subject, vendors, tab }: SuggestCtx): string[] {
  return pick(itemTabs(subject || "this item", vendors[0]), tab, "overview");
}

export const HOME_QUESTIONS = ["What needs my attention today?", "Which packages are ready to award, and who is recommended?",
  "Which equipment is most likely to arrive late, and why?", "Are any open alerts affecting my deliveries?"];
export const PACKAGES_QUESTIONS = ["Which packages are ready to award?", "Which packages are still waiting for bids?",
  "Which package has the biggest gap between the lowest and highest bid?", "Compare the bids side by side."];
export const ITEMS_QUESTIONS = ["Which items are likely to be late and why?", "Which supplier documents need to be resubmitted?",
  "What can I do to bring the late items forward?", "Which items are affected by open route alerts?"];
export const ALERTS_QUESTIONS = ["Which alerts are the most serious right now?", "Which items are affected by the open alerts?",
  "How much delay could the open alerts cause?", "What should I do about the most serious alert?"];
export const GOVERNANCE_QUESTIONS = ["How does the AI avoid making things up?", "Were hidden instructions found in any supplier document?",
  "Which AI results were saved in this project this week?", "Can the AI change data or award contracts?"];
export const SETTINGS_QUESTIONS = ["How do I change the language?", "How do I get fewer alerts?",
  "What can the assistant help me with in this project?", "Which suppliers are in this project?"];
