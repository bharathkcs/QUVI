"use client";
/** The assistant's first screen: a greeting, what it can see on this page, suggested questions in groups, and the most
 *  recent conversations to pick up again. */
import { useApp } from "@/lib/app";
import type { PageGuide } from "../assistant-guides";
import { Icon, IconName } from "../icons";
import { useChats } from "./history-list";

interface Group { title: string; icon: IconName; tone: string; qs: string[] }

const TOPICS: Group[] = [
  { title: "Bids & suppliers", icon: "scale", tone: "violet", qs: ["Compare the bids side by side.", "Which bid is recommended and why?", "What are the main risks before awarding?"] },
  { title: "Delivery & risk", icon: "truck", tone: "teal", qs: ["Which items are likely to be late and why?", "Are there disruptions on our delivery routes?"] },
  { title: "Documents & specs", icon: "file", tone: "sky", qs: ["What is the status of the submittal?", "What does the specification require for rated voltage?"] },
];

function Chips({ g, onAsk }: { g: Group; onAsk: (q: string) => void }) {
  const { t } = useApp();
  return (
    <div className={`wg t-${g.tone}`}>
      <div className="wg-h"><span className="wg-i"><Icon name={g.icon} size={14} /></span>{t(g.title)}</div>
      <div className="wg-qs">{g.qs.map((q) => <button key={q} type="button" className="wq" onClick={() => onAsk(t(q))}>
        <span>{t(q)}</span><Icon name="arrowRight" size={13} /></button>)}</div>
    </div>);
}

interface Props { guide: PageGuide; suggestions: string[]; onAsk: (q: string) => void; owner: string; projectId: string; onOpenChat: (id: string) => void; compactRecent: boolean }

export function AssistantWelcome({ guide, suggestions, onAsk, owner, projectId, onOpenChat, compactRecent }: Props) {
  const { t, me } = useApp();
  const recent = useChats(owner, projectId).slice(0, 3);
  const page: Group = { title: `On this page: ${guide.title}`, icon: guide.icon, tone: "iris", qs: [...new Set([...suggestions, ...guide.faq.map((f) => f.q)])].slice(0, 4) };
  return (
    <div className="as-welcome2">
      <div className="aw-hero">
        <span className="aw-orb" aria-hidden="true"><Icon name="sparkles" size={22} /></span>
        <h3>{t("Hi")}{me?.name ? ` ${me.name.split(" ")[0]}` : ""}, {t("what would you like to know?")}</h3>
        <p>{t("Ask anything about this project. I read your bids, specifications, supplier documents and saved results, and show the exact source for every fact.")}</p>
      </div>
      <Chips g={page} onAsk={onAsk} />
      <div className="wg-grid">{TOPICS.map((g) => <Chips key={g.title} g={g} onAsk={onAsk} />)}</div>
      {!compactRecent && recent.length > 0 && (
        <div className="aw-recent"><div className="as-label">{t("Pick up where you left off")}</div>
          {recent.map((c) => <button key={c.id} type="button" className="aw-rc" onClick={() => onOpenChat(c.id)}>
            <Icon name="history" size={14} /><span className="grow u-min0">{c.title}</span><span className="muted small">{c.turns.length} {t(c.turns.length === 1 ? "question" : "questions")}</span></button>)}
        </div>)}
      <div className="aw-promise">
        <span><Icon name="link" size={13} />{t("Every fact links to its source")}</span>
        <span><Icon name="help" size={13} />{t("Says so when it doesn't know")}</span>
        <span><Icon name="lock" size={13} />{t("Read-only: never changes data")}</span>
      </div>
    </div>);
}
