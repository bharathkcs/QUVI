"use client";
/** An assistant-style answer card: a small header naming who answered (QUVI and the agent), then the reply as plain
 *  prose with short points, then the actions. Used for the package recommendation so it reads like a chat reply. */
import { ReactNode } from "react";
import { useApp } from "@/lib/app";
import { Icon, IconName } from "../icons";

export interface AiPoint { icon: IconName; tone: string; text: string; action?: ReactNode }

interface AiCardProps { agent: string; meta?: ReactNode; label: string; id?: string; className?: string; children: ReactNode; footer?: ReactNode }

export function AiCard({ agent, meta, label, id, className = "", children, footer }: AiCardProps) {
  const { t } = useApp();
  return (
    <section className={`x-card ai-ans ${className}`} id={id} aria-label={label}>
      <header className="ai-head">
        <span className="ai-av" aria-hidden="true"><Icon name="sparkles" size={15} /></span>
        <span className="ai-who"><b>QUVI</b><span>{t(agent)}</span></span>
        {meta && <span className="ai-meta">{meta}</span>}
      </header>
      <div className="ai-body">{children}</div>
      {footer && <footer className="ai-foot">{footer}</footer>}
    </section>);
}

/** Short points under the reply: an icon in the point's colour, the text, and an optional action on the right. */
export function AiPoints({ points }: { points: AiPoint[] }) {
  if (!points.length) return null;
  return (
    <ul className="ai-points">{points.map((p, i) => (
      <li key={i} className={`tone-${p.tone}`}><Icon name={p.icon} size={15} /><span className="grow">{p.text}</span>{p.action}</li>))}</ul>);
}
