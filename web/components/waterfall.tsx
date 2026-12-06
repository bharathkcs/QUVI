"use client";
/** F-02: how each bid goes from the quoted price to the leveled ("true") price, one step at a time. CSS bars, no chart
 *  library. Every step is a button: a document source opens the page with the line boxed, a computed step shows what it
 *  was computed from. A vendor that cannot be compared shows why, instead of a leveled total. */
import { api, inr } from "@/lib/api";
import { humanize } from "@/lib/humanize";
import { useApp, useLoad } from "@/lib/app";
import { SourceItem, Waterfall, WaterfallStep, WaterfallVendor } from "@/lib/types";
import { Icon } from "./icons";
import { Empty, Panel, SourceRef, useOpenSource } from "./ui";

const STATUS: Record<string, { label: string; tone: string }> = {
  comparable: { label: "Comparable", tone: "ok" },
  not_comparable: { label: "Not comparable", tone: "bad" },
  insufficient_data: { label: "Not enough data", tone: "warn" },
};

/** Plain words for why a bid has no true price yet. */
const BLOCK_TEXT: Record<string, string> = {
  NOT_COMPARABLE_WITHOUT_CLARIFICATION: "Some scope is not priced. Ask the supplier before this bid can be compared.",
  MISSING_TOTAL: "The bid has no total price.", CURRENCY_UNKNOWN: "The currency of the bid is not clear.",
};

interface Scale { max: number }
const pctOf = (x: number, s: Scale) => `${Math.max(0, Math.min(100, (x / s.max) * 100))}%`;

function StepRow({ st, prev, scale, sources }: { st: WaterfallStep; prev: number; scale: Scale; sources: Record<string, SourceRef> }) {
  const { t } = useApp();
  const open = useOpenSource(sources);
  const total = st.step === "quoted_total" || st.step === "leveled_total";
  const end = st.running_total ?? (st.amount != null ? prev + (total ? 0 : st.amount) : prev);
  const from = total ? 0 : Math.min(prev, end);
  const to = total ? end : Math.max(prev, end);
  const src = (st.source_ids || []).map((id) => sources[id]).find(Boolean);
  const sign = !total && st.amount != null ? (st.amount >= 0 ? "+" : "−") : "";
  const kind = total ? "total" : st.amount != null && st.amount < 0 ? "down" : "up";
  const dupe = !!st.scope && t(st.label).toLowerCase().includes(st.scope.toLowerCase());
  const label = <>{t(st.label)}{st.scope && !dupe && <span className="small muted"> · {st.scope}</span>}</>;
  const body = (
    <>
      <span className="wf-label">{label}{st.computed && <span className="small muted"> ({t("computed")})</span>}</span>
      <span className="wf-track" aria-hidden="true">
        {st.amount != null && <span className={`wf-bar ${kind}`} style={{ left: pctOf(from, scale), width: `calc(${pctOf(to - from, scale)} + 2px)` }} />}
      </span>
      <span className="wf-amt num">{st.amount == null ? <span className="muted">{t("Not priced")}</span> : <>{sign}{inr(Math.abs(st.amount))}</>}</span>
    </>);
  if (!src) return <li className={`wf-row ${kind}`}><div className="wf-static">{body}</div></li>;
  return (
    <li className={`wf-row ${kind}`}>
      <button type="button" className="wf-btn" data-wf-src={st.source_ids?.[0]} onClick={() => open(src)}
        title={src.type === "document" ? t("See the line in the document") : t("See what this was computed from")}>
        {body}<Icon name={src.type === "document" ? "file" : "info"} size={13} />
      </button>
    </li>);
}

/** The running total before each step, so every row can show how far it moves the price. */
function runningBefore(steps: WaterfallStep[]): number[] {
  const before: number[] = [];
  let running = 0;
  for (const s of steps) {
    before.push(running);
    running = s.running_total ?? (s.amount != null ? (s.step === "quoted_total" ? s.amount : running + s.amount) : running);
  }
  return before;
}

function VendorFall({ v, scale, sources }: { v: WaterfallVendor; scale: Scale; sources: Record<string, SourceRef> }) {
  const { t } = useApp();
  const st = STATUS[v.status] || { label: v.status, tone: "grey" };
  const before = runningBefore(v.steps);
  return (
    <section className="wf-vendor" aria-label={v.vendor}>
      <header className="row space">
        <h3 className="u-m0">{v.vendor}</h3>
        <span className={`chip nodot ${st.tone}`}><Icon name={st.tone === "ok" ? "check" : "alert"} size={12} />{t(st.label)}</span>
      </header>
      <ol className="wf-steps">{v.steps.map((s, i) => <StepRow key={`${s.step}-${i}`} st={s} prev={before[i]} scale={scale} sources={sources} />)}</ol>
      {v.leveled_total != null && v.status === "comparable"
        ? <p className="wf-final"><span>{t("True price")}</span><b>{inr(v.leveled_total)}</b></p>
        : <div className="notice warn wf-block" role="note"><Icon name="alert" size={16} />
          <div><b>{t("No true price: this bid cannot be compared yet.")}</b>
            {v.block_reasons.length > 0 && <ul className="u-m0">{v.block_reasons.map((r) => <li key={r}>{t(BLOCK_TEXT[r] || humanize(r))}</li>)}</ul>}</div></div>}
    </section>);
}

/** The panel for the package page. Renders nothing while the backend has no comparison (404). */
export function WaterfallPanel({ pkgId, tick }: { pkgId: string; tick: number }) {
  const { t } = useApp();
  const [w, err] = useLoad(() => api<Waterfall>(`/packages/${pkgId}/leveling/waterfall`), [pkgId, tick]);
  if (err || !w) return null;
  const sources: Record<string, SourceRef> = Object.fromEntries(w.sources.filter((s: SourceItem) => s.id).map((s) => [s.id as string, s as SourceRef]));
  const max = Math.max(1, ...w.vendors.flatMap((v) => v.steps.map((s) => Math.max(s.running_total ?? 0, s.amount ?? 0))), ...w.vendors.map((v) => v.leveled_total ?? 0));
  return (
    <Panel icon="layers" title={t("From quoted price to true price")} id="waterfall"
      sub={t("Each step that changes a bid, with its source. Select a step to see where it comes from.")}>
      {w.vendors.length ? <div className="wf-grid">{w.vendors.map((v) => <VendorFall key={v.vendor} v={v} scale={{ max }} sources={sources} />)}</div>
        : <Empty icon="scale" tone="grey" title={t("No comparison yet.")} />}
    </Panel>);
}
