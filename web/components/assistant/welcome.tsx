"use client";
/** The assistant's empty state: a greeting and four suggested questions for the page (and tab) on screen. Past
 *  conversations live behind the history button. */
import { useApp } from "@/lib/app";
import type { PageGuide } from "../assistant-guides";
import { Icon } from "../icons";

const MAX_SUGGESTIONS = 4;

interface Props { guide: PageGuide; suggestions: string[]; onAsk: (q: string) => void }

/** The page's own questions first, topped up with its how-to questions, without repeats. */
export function pickSuggestions(guide: PageGuide, suggestions: string[]): string[] {
  return [...new Set([...suggestions, ...guide.faq.map((f) => f.q)].filter(Boolean))].slice(0, MAX_SUGGESTIONS);
}

export function AssistantWelcome({ guide, suggestions, onAsk }: Props) {
  const { t, me } = useApp();
  const picks = pickSuggestions(guide, suggestions);
  const first = me?.name ? ` ${me.name.split(" ")[0]}` : "";
  return (
    <div className="as-welcome2">
      <span className="as-wel-orb" aria-hidden="true"><Icon name="sparkles" size={20} /></span>
      <h3>{t("Hi")}{first}, {t("what would you like to know?")}</h3>
      <p className="as-wel-sub">{t("I answer from this project's documents and show where every fact comes from.")}</p>
      <div className="as-wel-l"><Icon name={guide.icon} size={12} />{t("Suggested for")} {t(guide.title)}</div>
      <div className="wg-qs">{picks.map((q) => <button key={q} type="button" className="wq" onClick={() => onAsk(t(q))}>
        <span>{t(q)}</span><Icon name="arrowRight" size={13} /></button>)}</div>
    </div>);
}
