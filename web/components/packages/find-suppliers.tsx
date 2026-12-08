"use client";
/** TRACK03 Step 7: Find suppliers (Vendor discovery) on the Invitations tab. Every company comes with its source link and
 *  why it matched; a company seen in only one source is marked. Picked names are added to the invite list (the buyer
 *  adds the email). When discovery is off, the reason is shown instead of an empty list. */
import { useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp } from "@/lib/app";
import type { DiscoveryEnvelope, FoundCompany, PackageRow } from "@/lib/models";
import { Icon } from "../icons";
import { Badge } from "../x";

function Company({ c, on, flip }: { c: FoundCompany; on: boolean; flip: () => void }) {
  const { t } = useApp();
  return (
    <li className="fs-row">
      <label className="fs-pick"><input type="checkbox" checked={on} onChange={flip} /><b>{c.name}</b></label>
      {c.flags.includes("ONLY_ONE_SOURCE") && <Badge tone="attn">{t("Only one source")}</Badge>}
      <span className="small">{c.location || t("Location not stated")} · {c.why_relevant}</span>
      <span className="small fs-links">{c.sources.map((s) => <a key={s.url} href={s.url} target="_blank" rel="noopener noreferrer">{s.name}</a>)}</span>
    </li>);
}

/** A short, plain note when the search returned nothing. Setting names (environment variables) are never shown to users. */
function noResultText(res: DiscoveryEnvelope): string {
  const why = `${res.handoff_reason || ""} ${res.summary || ""}`;
  if (/\boff\b|approve|not (set up|configured)/i.test(why)) return "Supplier search is not set up on this server yet. Ask whoever runs QUVI to switch it on.";
  if ((res.warnings || []).some((w) => /could not be searched/i.test(w))) {
    return "Supplier search could not reach the web just now (for example, the AI account may be out of credit). Please try again later.";
  }
  return "No matching suppliers found. Try a shorter description or another region.";
}

export function FindSuppliers({ p, onAdd }: { p: PackageRow; onAdd: (names: string[]) => void }) {
  const { t, project } = useApp();
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<DiscoveryEnvelope | null>(null);
  const [err, setErr] = useState("");
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const search = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault(); const f = new FormData(e.currentTarget); setBusy(true); setErr("");
    try {
      setRes(await api<DiscoveryEnvelope>("/agents/discover-vendors", { method: "POST", body: {
        category: String(f.get("category")), rating: String(f.get("rating") || "") || null, region: String(f.get("region") || "") || null } }));
      setPicked(new Set());
    } catch (er) { setErr(errorText(er)); } finally { setBusy(false); }
  };
  const flip = (n: string) => setPicked((s) => { const x = new Set(s); if (x.has(n)) x.delete(n); else x.add(n); return x; });
  const rows = res?.result.companies || [];
  return (
    <section className="fs">
      <p className="small muted fs-hint">{t("QUVI searches public company listings for suppliers of this equipment. Pick the ones you want, then add their email.")}</p>
      <form className="fs-form" onSubmit={search}>
        <label>{t("Equipment")}<input name="category" required maxLength={120} defaultValue={p.category || p.title} /></label>
        <label>{t("Size or rating (optional)")}<input name="rating" maxLength={40} placeholder={t("For example 500 kVA")} /></label>
        <label>{t("Region (optional)")}<input name="region" maxLength={80} defaultValue={project?.site_city || ""} /></label>
        <button disabled={busy}><Icon name="search" size={14} />{t(busy ? "Searching..." : "Find suppliers")}</button>
      </form>
      {err && <p className="small tone-bad" role="alert">{err}</p>}
      {res && !rows.length && <p className="fs-note" role="status"><Icon name="info" size={13} />{t(noResultText(res))}</p>}
      {rows.length > 0 && <>
        <ul className="fs-list">{rows.map((c) => <Company key={c.name} c={c} on={picked.has(c.name)} flip={() => flip(c.name)} />)}</ul>
        <button type="button" className="ghost" disabled={!picked.size} onClick={() => onAdd([...picked])}>
          <Icon name="plus" size={14} />{t("Add to the invite list")} ({picked.size})</button></>}
    </section>);
}
