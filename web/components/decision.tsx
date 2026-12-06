"use client";
/** F-06: the decision record for a package's award. Who decided (the recommendation is made by rules; the award by a
 *  named person), a short hash of the inputs it was made on, the rules and model versions, and whether the audit chain
 *  is intact. When the inputs changed after the recommendation the record is STALE: a banner says so and the award
 *  button is blocked (the backend also refuses with 409 inputs_changed) until a person approves the new inputs. */
import { useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import { AuditVerify, DecisionRecord, PackageAnswer } from "@/lib/types";
import { Icon } from "./icons";


export interface PackageTrust { answer: PackageAnswer | null; decision: DecisionRecord | null; audit: AuditVerify | null }

const settle = <T,>(p: Promise<T>): Promise<T | null> => p.catch(() => null);

/** Loads the answer, its decision record and the audit check. Each part is optional (404 = not there yet). */
export function usePackageTrust(pkgId: string, tick: number, enabled = true): [PackageTrust | undefined, () => void] {
  const [d, , reload] = useLoad(async () => {
    if (!enabled) return { answer: null, decision: null, audit: null };
    const [answer, audit] = await Promise.all([settle(api<PackageAnswer>(`/packages/${pkgId}/answer`)), settle(api<AuditVerify>("/audit/verify"))]);
    const decision = answer?.decision_id ? await settle(api<DecisionRecord>(`/decisions/${answer.decision_id}`)) : null;
    return { answer, decision, audit };
  }, [pkgId, tick, enabled]);
  return [d, reload];
}

export const isStale = (d: DecisionRecord | null | undefined) => !!d && (d.stale || d.status === "STALE");

function StatusChip({ d }: { d: DecisionRecord }) {
  const { t } = useApp();
  if (isStale(d)) return <span className="chip nodot bad"><Icon name="alert" size={12} />{t("Stale")}</span>;
  if (d.status === "pending") return <span className="chip nodot info"><Icon name="clock" size={12} />{t("Waiting for a person")}</span>;
  return <span className="chip nodot ok"><Icon name="check" size={12} />{t("Decided")}</span>;
}

function StaleBanner({ d, busy, approve }: { d: DecisionRecord | null; busy: boolean; approve: () => void }) {
  const { t } = useApp();
  return (
    <div className="notice bad" role="alert" id="stale-banner"><Icon name="alert" size={18} />
      <div><b>{t("The inputs changed after this recommendation.")}</b> {d?.stale_reason || t("A bid, a rule or a document changed since it was made.")}{" "}
        {t("Award is blocked until a person approves the new inputs.")}
        <div className="u-mt-8"><button type="button" className="sm" disabled={busy} onClick={approve}>{t("Review and approve the new inputs")}</button></div></div></div>);
}

function AuditChip({ audit }: { audit: AuditVerify | null }) {
  const { t } = useApp();
  if (audit == null) return <span className="na-chip">{t("Not checked yet")}</span>;
  return audit.ok ? <span className="chip nodot ok"><Icon name="check" size={12} />{t("Intact: no record was changed")}</span>
    : <span className="chip nodot bad"><Icon name="xCircle" size={12} />{t("Broken")}{audit.broken_id ? ` · ${audit.broken_id}` : ""}</span>;
}

/** How the recommendation was decided, shown inside the recommendation: who made it, who decides, whether the audit trail
 *  is intact. When the inputs changed after the recommendation, the STALE banner blocks the award until a person approves. */
export function DecisionPanel({ trust, onChange }: { trust: PackageTrust; onChange: () => void }) {
  const { t, toast } = useApp();
  const [busy, setBusy] = useState(false);
  const { answer, decision: d, audit } = trust;
  if (!answer && !d) return null;
  const approve = async () => {
    if (!d) return;
    setBusy(true);
    try { await api(`/decisions/${d.id}/approve`, { method: "POST", body: { role: "buyer" } }); toast(t("New inputs approved. You can award now."), "ok"); onChange(); }
    catch (e) { toast(errorText(e), "bad"); }
    finally { setBusy(false); }
  };
  const by = answer?.decided_by === "rules" ? t("Procurement rules (no AI involved)") : answer?.decided_by || t("Not recorded");
  return (
    <section className={`rec-how ${isStale(d) ? "stale" : ""}`} id="decision-panel" aria-labelledby="decision-h">
      <h3 id="decision-h">{t("How this was decided")}{d && <StatusChip d={d} />}</h3>
      {isStale(d) && <StaleBanner d={d} busy={busy} approve={approve} />}
      <ul>
        <li><Icon name="scale" size={14} /><span>{t("Recommended by")}</span><b>{by}</b></li>
        <li><Icon name="users" size={14} /><span>{t("Award decided by")}</span><b>{d?.decided_by || t("You, when you confirm")}</b></li>
        <li><Icon name="lock" size={14} /><span>{t("Audit trail")}</span><AuditChip audit={audit} /></li>
        {d?.rules_version && <li><Icon name="book" size={14} /><span>{t("Rules version")}</span><b>{d.rules_version}</b></li>}
      </ul>
    </section>);
}
