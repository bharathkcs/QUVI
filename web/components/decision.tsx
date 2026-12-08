"use client";
/** F-06: the decision record for a package's award. Who decided (the recommendation is made by rules; the award by a
 *  named person), a short hash of the inputs it was made on, the rules and model versions, and whether the audit chain
 *  is intact. When the inputs changed after the recommendation the record is STALE: a banner says so and the award
 *  button is blocked (the backend also refuses with 409 inputs_changed) until a person approves the new inputs. */
import { useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import type { AuditVerify, DecisionRecord, PackageAnswer } from "@/lib/types";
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

function StaleBanner({ d, busy, approve }: { d: DecisionRecord | null; busy: boolean; approve: () => void }) {
  const { t } = useApp();
  return (
    <div className="notice bad" role="alert" id="stale-banner"><Icon name="alert" size={18} />
      <div><b>{t("The inputs changed after this recommendation.")}</b> {d?.stale_reason || t("A bid, a rule or a document changed since it was made.")}{" "}
        {t("Award is blocked until a person approves the new inputs.")}
        <div className="u-mt-8"><button type="button" className="sm" disabled={busy} onClick={approve}>{t("Review and approve the new inputs")}</button></div></div></div>);
}

/** The decision record behind the recommendation stays on the server (who decided, rules version, audit chain); the
 *  Overview shows only what needs action: when the inputs changed after the recommendation, the STALE banner blocks the
 *  award until a person approves the new inputs. Nothing is shown otherwise. */
export function DecisionPanel({ trust, onChange }: { trust: PackageTrust; onChange: () => void }) {
  const { t, toast } = useApp();
  const [busy, setBusy] = useState(false);
  const d = trust.decision;
  if (!isStale(d)) return null;
  const approve = async () => {
    if (!d) return;
    setBusy(true);
    try { await api(`/decisions/${d.id}/approve`, { method: "POST", body: { role: "buyer" } }); toast(t("New inputs approved. You can award now."), "ok"); onChange(); }
    catch (e) { toast(errorText(e), "bad"); }
    finally { setBusy(false); }
  };
  return <section className="rec-how stale" id="decision-panel" aria-label={t("Inputs changed")}><StaleBanner d={d} busy={busy} approve={approve} /></section>;
}
