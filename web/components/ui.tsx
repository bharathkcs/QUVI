"use client";
import dynamic from "next/dynamic";
import Link from "next/link";
import { ReactNode, useId } from "react";
import { errorText } from "@/lib/api";
import { useApp } from "@/lib/app";
import { docName, humanize, niceDate, trust } from "@/lib/humanize";
import { Icon, IconName } from "./icons";
import { DetailScope } from "./x";

/** The page viewer loads when a source is first opened. */
const EvidenceView = dynamic(() => import("./evidence").then((m) => m.EvidenceView), { ssr: false });

export type Tone = "accent" | "ok" | "warn" | "bad" | "info" | "grey";

/** The icon each status tone carries, so state is never shown by colour alone (WCAG 1.4.1). */
const TONE_ICON: Partial<Record<string, IconName>> = { ok: "check", warn: "alert", bad: "xCircle", info: "info" };

/** A small status label: an icon for the tone plus the text. `cls` is the tone (ok, warn, bad, info, grey, accent). */
export function Chip({ label, cls }: { label: ReactNode; cls?: string }) {
  const icon = TONE_ICON[(cls ?? "").split(" ")[0]];
  if (!icon) return <span className={`chip ${cls ?? ""}`}>{label}</span>;
  return <span className={`chip nodot ${cls}`}><Icon name={icon} size={12} />{label}</span>;
}

/** An (i) that explains a term on hover or keyboard focus. */
export function Tip({ text, label }: { text: string; label?: string }) {
  const id = useId();
  return (
    <span className="tip" role="button" tabIndex={0} aria-describedby={id} aria-label={label || "More information"}>
      <Icon name="info" size={13} />
      <span role="tooltip" id={id} className="tip-box">{text}</span>
    </span>
  );
}

interface PanelProps {
  icon: IconName;
  title: ReactNode;
  tone?: Tone;
  /** One line under the title saying what the panel is for. */
  sub?: ReactNode;
  tip?: string;
  extra?: ReactNode;
  id?: string;
  className?: string;
  /** Content sits edge to edge (tables, lists): no inner padding. */
  flush?: boolean;
  children: ReactNode;
}

/** A section of a page: a header (tinted icon, title, optional hint and actions) over its content. */
export function Panel({ icon, title, tone = "accent", sub, tip, extra, id, className = "", flush, children }: PanelProps) {
  const hid = useId();
  return (
    <section id={id} className={`card panel ${flush ? "flush" : ""} ${className}`} aria-labelledby={hid}>
      <div className="panel-head">
        <span className={`ptile ${tone}`}><Icon name={icon} size={16} /></span>
        <div className="ph-text"><h2 id={hid}>{title}{tip && <Tip text={tip} />}</h2>{sub && <div className="ph-sub">{sub}</div>}</div>
        {extra && <div className="ph-extra">{extra}</div>}
      </div>
      <DetailScope><div className="panel-body">{children}</div></DetailScope>
    </section>
  );
}

export interface Fact { label: ReactNode; value: ReactNode; tone?: "ok" | "bad" | "warn"; tip?: string }

interface PageHeadProps {
  title: ReactNode; sub?: ReactNode; actions?: ReactNode; overline?: string; crumbs?: { href: string; label: string }[];
  /** A status badge beside the title. */
  status?: ReactNode;
  /** Key figures in boxes under the title. */
  facts?: Fact[];
  /** Anything else that belongs to the header, e.g. a progress tracker. */
  below?: ReactNode;
  icon?: IconName;
}

/** The header of a page: a soft icon tile, the title with its purpose behind an (i), actions on the right, then key figures
 *  in small tiles and anything else (tabs, a tracker). Detail pages also show where they sit (breadcrumbs). */
export function PageHead({ title, sub, actions, overline, crumbs, status, facts, below, icon }: PageHeadProps) {
  const subIsText = typeof sub === "string";
  return (
    <header className="page-head">
      {crumbs && <nav className="crumbs" aria-label="Breadcrumb">{crumbs.map((c) => <span key={c.href} className="row u-gap-6">
        <Link href={c.href}>{c.label}</Link><Icon name="chevronRight" size={12} /></span>)}</nav>}
      {!crumbs && overline && <div className="overline">{overline}</div>}
      <div className="ph-main">
        {icon && <span className="ph-icon" aria-hidden="true"><Icon name={icon} size={19} /></span>}
        <div className="ph-title"><h1>{title}</h1>{subIsText && <Tip text={sub as string} label="About this page" />}{status}</div>
        {actions && <div className="actions">{actions}</div>}
      </div>
      {sub && !subIsText && <div className="sub">{sub}</div>}
      {facts && facts.length > 0 && (
        <dl className="facts">{facts.map((f, i) => (
          <div key={i}><dt>{f.label}{f.tip && <Tip text={f.tip} />}</dt><dd className={f.tone || ""}>{f.value}</dd></div>))}</dl>)}
      {below && <div className="below">{below}</div>}
    </header>
  );
}

interface StatProps { label: string; value: ReactNode; of?: ReactNode; icon: IconName; tone: Tone; hint?: ReactNode; tip?: string; href?: string }

/** A headline figure in its own tile: a quiet icon, the label (with an explanation), the value and a short hint. */
export function Stat({ label, value, of, icon, tone, hint, tip, href }: StatProps) {
  const body = (
    <>
      <span className="ptile line"><Icon name={icon} size={17} /></span>
      <span className="stat-body">
        <span className="stat-label">{label}{tip && <Tip text={tip} />}</span>
        <span className={`stat-value tone-${tone}`}>{value}{of != null && <small> / {of}</small>}</span>
        {hint && <span className="stat-hint">{hint}</span>}
      </span>
      {href && <Icon name="chevronRight" size={15} />}
    </>);
  return href ? <Link href={href} className={`stat ${tone}`}>{body}</Link> : <div className={`stat ${tone}`}>{body}</div>;
}

/** Shimmering placeholders while a page loads. */
export function Skeleton({ rows = 3, height = 120 }: { rows?: number; height?: number }) {
  const { t } = useApp();
  return (
    <div role="status" aria-busy="true" aria-label={t("Loading…")} className="stack">
      <div className="sk sk-title" />
      {Array.from({ length: rows }, (_, i) => <div key={i} className="sk" style={{ height }} />)}
    </div>
  );
}

/** A quiet empty state: an icon, a line in bold, and an optional hint or action. */
export function Empty({ icon = "check", title, hint, tone = "ok", action }: { icon?: IconName; title: ReactNode; hint?: ReactNode; tone?: Tone; action?: ReactNode }) {
  return (
    <div className="empty"><span className={`ptile lg ${tone}`}><Icon name={icon} size={20} /></span><b>{title}</b>{hint && <span className="small">{hint}</span>}{action}</div>
  );
}

/** A failed load: what went wrong in plain words, and a way to try again. */
export function ErrorCard({ err, retry }: { err: unknown; retry?: () => void }) {
  const { t } = useApp();
  return (
    <div className="card badbox" role="alert">
      <Empty icon="alert" tone="bad" title={t("We couldn't load this.")} hint={errorText(err)}
        action={retry && <button className="ghost" onClick={retry}><Icon name="refresh" size={16} />{t("Try again")}</button>} />
    </div>
  );
}

export const initialsOf = (name: string): string =>
  name.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w.charAt(0).toUpperCase()).join("") || "?";

export const Avatar = ({ name, lg }: { name: string; lg?: boolean }) => <span className={`avatar ${lg ? "lg" : ""}`} aria-hidden="true">{initialsOf(name)}</span>;

export function TrustChip({ label }: { label: string }) {
  const { t } = useApp();
  const x = trust(label);
  return <Chip label={t(x.label)} cls={x.tone} />;
}

export function RiskChip({ p }: { p: number }) {
  const { t } = useApp();
  return <Chip label={p >= 0.6 ? t("Likely late") : p >= 0.3 ? t("At risk") : t("On track")} cls={p >= 0.6 ? "bad" : p >= 0.3 ? "warn" : "ok"} />;
}

export function useFmtDate() {
  const { locale } = useApp();
  return (d?: string | null) => (d ? new Date(d).toLocaleString(locale, { day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" }) : "—");
}

export function useNiceDate() {
  const { locale } = useApp();
  return (d?: string | null) => niceDate(d, locale);
}

/** Where a figure came from: a document line (opens the page) or a computed value (opens a note with its inputs). */
export interface SourceRef {
  type?: string; filename?: string; page?: number; line_start?: number; line_end?: number | null;
  quote?: string | null; description?: string | null; verified?: boolean;
  bbox?: [number, number, number, number] | null; computed?: boolean; inputs?: Record<string, unknown>[];
}

/** The cited page of a document with the quoted line(s) highlighted, so anyone can check the figure themselves (F-03). */
export function PdfHighlight({ projectId, src }: { projectId: string; src: SourceRef }) {
  return <EvidenceView projectId={projectId} target={{ filename: src.filename, page: src.page || 1, bbox: src.bbox || null,
    lineStart: src.line_start, lineEnd: src.line_end, quote: src.quote, verified: src.verified }} />;
}

const inputText = (v: unknown): string => (v == null ? "—" : typeof v === "object" ? JSON.stringify(v) : String(v));

/** "Computed from": every input of a computed value, each one openable when it points at a source. */
function ComputedNote({ s, sources }: { s: SourceRef; sources?: Record<string, SourceRef> }) {
  const { t } = useApp();
  const open = useOpenSource(sources);
  const inputs = s.inputs || [];
  return (
    <>
      <p>{s.quote || s.description || t("A value worked out by the app from the documents.")}</p>
      {inputs.length > 0 && <><h3>{t("Computed from")}</h3>
        <ul className="computed-inputs">{inputs.map((inp, i) => {
          const sid = typeof inp.source_id === "string" ? inp.source_id : null;
          const text = Object.entries(inp).filter(([k]) => k !== "source_id").map(([k, v]) => `${humanize(k)}: ${inputText(v)}`).join(" · ");
          return <li key={i}>{text}{sid && sources?.[sid] && <> <button type="button" className="ghost sm" onClick={() => open(sources[sid])}>
            {t("See source")}</button></>}</li>;
        })}</ul></>}
      <p className="small muted">{t("This comes from a saved, auditable result. See AI governance → Audit trail for the full record.")}</p>
    </>);
}

/** Opens a cited source: a document page with the line highlighted, or a note for a computed value. `sources` lets a
 *  computed value's inputs open their own documents. */
export function useOpenSource(sources?: Record<string, SourceRef>) {
  const { drawer, project, t } = useApp();
  return (s: SourceRef | null | undefined) => {
    if (!s) return;
    if (s.type !== "document" || !s.filename) {
      drawer(t("Where this comes from"), <ComputedNote s={s} sources={sources} />);
      return;
    }
    drawer(`${docName(s.filename)} · ${t("page")} ${s.page}`, <PdfHighlight projectId={project?.id ?? ""} src={s} />);
  };
}

export const fmtDay = niceDate;

interface SourceCellProps {
  /** The source id; without one the cell is plain text. */
  sid?: string | null;
  /** Which data attribute carries the id (tests and the tour look for `data-src` on bid figures, `data-ssrc` on spec clauses). */
  attr?: "src" | "ssrc";
  title: string;
  className?: string;
  onOpen: () => void;
  children: ReactNode;
}

/** A table cell that opens its evidence. The click target is a real button, so it works with Tab, Enter and Space. */
export function SourceCell({ sid, attr = "src", title, className = "", onOpen, children }: SourceCellProps) {
  if (!sid) return <td className={className}>{children}</td>;
  const data = { [`data-${attr}`]: sid };
  return (
    <td className={`cell-link ${className}`} {...data}>
      <button type="button" className="cell-btn" title={title} onClick={onOpen}>{children}</button>
    </td>
  );
}
