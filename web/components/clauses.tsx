"use client";
/** F-04: the A4 clause matrix for one item's submittal. A coverage bar ("41 of 44 clauses checked, 3 need a person"),
 *  then one row per clause: status (icon + label), what the specification asks for, what the supplier offers, the basis,
 *  and the evidence on hover or keyboard focus. Clauses that could not be assessed are listed, never hidden. */
import { useId } from "react";
import { api } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import { humanize } from "@/lib/humanize";
import { Clause, ClauseMatrix as Matrix } from "@/lib/types";
import { Icon, IconName } from "./icons";
import { Panel, SourceRef, useOpenSource } from "./ui";

const STATUS: Record<string, { label: string; icon: IconName; tone: string }> = {
  COMPLIES: { label: "Complies", icon: "check", tone: "ok" },
  DEVIATES: { label: "Deviates", icon: "xCircle", tone: "bad" },
  MISSING: { label: "Missing", icon: "alert", tone: "bad" },
  NEEDS_REVIEW: { label: "Needs review", icon: "eye", tone: "warn" },
  NOT_ASSESSED: { label: "Not assessed", icon: "help", tone: "grey" },
};
const NEEDS_PERSON = new Set(["NEEDS_REVIEW", "NOT_ASSESSED"]);

export function ClauseStatus({ status }: { status: string | null }) {
  const { t } = useApp();
  const s = STATUS[status || "NOT_ASSESSED"] || { label: humanize(status || ""), icon: "info" as IconName, tone: "grey" };
  return <span className={`chip nodot ${s.tone}`}><Icon name={s.icon} size={12} />{t(s.label)}</span>;
}

const show = (v: unknown, unit?: string | null) => (v == null || v === "" ? null : `${typeof v === "object" ? JSON.stringify(v) : String(v)}${unit ? ` ${unit}` : ""}`);

interface EvidenceLine { text?: string; quote?: string; page?: number }
const evidenceLines = (c: Clause): EvidenceLine[] => {
  const e: unknown = c.evidence;
  if (Array.isArray(e)) return e.filter((x): x is EvidenceLine => typeof x === "object" && x !== null);
  if (e && typeof e === "object") return [e as EvidenceLine];
  if (typeof e === "string") return [{ text: e }];
  return [];
};

function evidenceText(c: Clause, src?: SourceRef): string | null {
  if (src?.quote) return src.quote;
  const first = evidenceLines(c)[0];
  return first?.text || first?.quote || c.reason || null;
}

const OP_WORD: Record<string, string> = { min: "at least", max: "at most", eq: "exactly", one_of_or_better: "one of, or better than", equals_or_approved_equal: "this or an approved equal" };
export const opWord = (op?: string | null): string => (op ? OP_WORD[op] || humanize(op).toLowerCase() : "");

/** The basis of a verdict in words: the rating conditions when the documents give them, else how the values compare. */
function basisText(c: Clause): string | null {
  const b: unknown = c.basis;
  if (typeof b === "string" && b) return humanize(b);
  const parts: string[] = [];
  if (b && typeof b === "object") {
    for (const [side, v] of Object.entries(b as Record<string, { basis?: string | null; duration_s?: number | null } | null>)) {
      if (!v) continue;
      const bits = [v.basis, v.duration_s ? `${v.duration_s} s` : null].filter(Boolean).join(", ");
      if (bits) parts.push(`${side === "spec" ? "Spec" : "Offer"}: ${bits}`);
    }
  }
  if (parts.length) return parts.join(" · ");
  const sv = show(c.spec_value, c.spec_unit), ov = show(c.offered_value, c.offered_unit);
  if (sv && ov) return `${ov} offered against ${opWord(c.operator) || "required"} ${sv}`;
  return null;
}

/** The document a clause's evidence sits in: its own source, else the supplier document cited on the same page. */
function clauseSource(c: Clause, sources: Record<string, SourceRef>): SourceRef | undefined {
  const own = (c.source_ids || []).map((id) => sources[id]).find(Boolean);
  if (own) return own;
  const line = evidenceLines(c)[0];
  if (!line?.page) return undefined;
  const doc = Object.values(sources).find((s) => s.type === "document" && /submittal|datasheet/i.test(s.filename || "") && s.page === line.page);
  return doc ? { ...doc, quote: line.text || doc.quote, line_start: undefined, line_end: undefined } : undefined;
}

function Row({ c, sources }: { c: Clause; sources: Record<string, SourceRef> }) {
  const { t } = useApp();
  const open = useOpenSource(sources);
  const src = clauseSource(c, sources);
  const ev = evidenceText(c, src);
  const basis = basisText(c);
  const tipId = useId();
  return (
    <tr className={c.status === "NOT_ASSESSED" ? "cl-na" : undefined}>
      <th scope="row"><span className="mono small">{c.req_code}</span> {c.parameter}
        {c.mandatory === false && <span className="small muted"> ({t("optional")})</span>}</th>
      <td><ClauseStatus status={c.status} /></td>
      <td>{show(c.spec_value, c.spec_unit) ? <>{c.operator && <span className="muted">{t(opWord(c.operator))} </span>}{show(c.spec_value, c.spec_unit)}</> : <span className="na">{t("Not specified")}</span>}</td>
      <td>{show(c.offered_value, c.offered_unit) ?? <span className="muted">{t("Not stated")}</span>}</td>
      <td className="small">{basis ?? <span className="na">{t("Not specified")}</span>}{c.reason && <div className="muted">{c.reason}</div>}</td>
      <td className="ev-cell">{src || ev ? <>
        <button type="button" className="ghost sm" aria-describedby={ev ? tipId : undefined} disabled={!src} onClick={() => src && open(src)}>
          <Icon name="file" size={13} />{t("Evidence")}</button>
        {ev && <span role="tooltip" id={tipId} className="ev-tip">“{ev}”</span>}</> : <span className="na small">{t("No line found")}</span>}</td>
    </tr>);
}

/** The clause matrix panel on the item page. Renders nothing until the item has a submittal check (404). */
export function ClauseMatrixPanel({ itemId, tick }: { itemId: string; tick: number }) {
  const { t } = useApp();
  const [m, err] = useLoad(() => api<Matrix>(`/items/${itemId}/clauses`), [itemId, tick]);
  if (err || !m) return null;
  const sources: Record<string, SourceRef> = Object.fromEntries(m.sources.filter((s) => s.id).map((s) => [s.id as string, s as SourceRef]));
  const { checked, total } = m.coverage;
  const person = m.clauses.filter((c) => NEEDS_PERSON.has(String(c.status))).length;
  const pct = total ? Math.round((checked / total) * 100) : 0;
  const summary = t("{checked} of {total} clauses checked, {n} need a person").replace("{checked}", String(checked))
    .replace("{total}", String(total)).replace("{n}", String(person));
  return (
    <Panel icon="layers" title={t("Clause by clause")} id="clauses" flush
      sub={t("Each clause of your specification against the supplier's document. Hover or focus Evidence to read the line.")}>
      <div className="cov">
        <p className="cov-text"><b>{summary}</b></p>
        <div className="cov-bar" role="progressbar" aria-valuemin={0} aria-valuemax={total} aria-valuenow={checked} aria-label={summary}>
          <span style={{ width: `${pct}%` }} /></div>
        {(m.unreadable_pages || []).length > 0 && <p className="small warn-text"><Icon name="alert" size={13} /> {t("Pages that could not be read")}: {(m.unreadable_pages || []).join(", ")}</p>}
      </div>
      <div className="tablewrap" tabIndex={0}><table className="dt clause-matrix">
        <caption className="sr-only">{summary}</caption>
        <thead><tr><th scope="col">{t("Clause")}</th><th scope="col">{t("Status")}</th><th scope="col">{t("Specification asks for")}</th>
          <th scope="col">{t("Supplier offers")}</th><th scope="col">{t("Basis")}</th><th scope="col">{t("Evidence")}</th></tr></thead>
        <tbody>{m.clauses.map((c, i) => <Row key={`${c.req_code}-${i}`} c={c} sources={sources} />)}</tbody>
      </table></div>
    </Panel>);
}
