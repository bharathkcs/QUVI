"use client";
/** TRACK03 Step 10: Update ETA on an item. The buyer records when the equipment will arrive (a supplier call, a carrier
 *  page); a shipping notice email does the same by itself. Logged on the item's history; Delivery risk runs again. */
import { FormEvent, useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp } from "@/lib/app";
import { niceDate } from "@/lib/humanize";
import type { ItemRow } from "@/lib/models";
import { Icon } from "../icons";

export function EtaForm({ i, onDone }: { i: ItemRow; onDone: () => void }) {
  const { t, toast } = useApp();
  const [busy, setBusy] = useState(false);
  const save = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault(); const f = new FormData(e.currentTarget); setBusy(true);
    try {
      await api(`/items/${i.id}/eta`, { method: "POST", body: { eta: String(f.get("eta")), note: String(f.get("note") || "") || null } });
      toast(t("Expected arrival saved. The delivery risk was worked out again."), "ok"); onDone();
    } catch (er) { toast(errorText(er), "bad"); } finally { setBusy(false); }
  };
  const tr = i.tracking;
  return (
    <div className="eta">
      {i.shipped_eta ? <p className="small"><b>{niceDate(i.shipped_eta)}</b> · {i.eta_source}
        {tr?.number && <> · {tr.carrier || t("Carrier")} {tr.number}</>}</p>
        : <p className="small">{t("Not shipped yet: the arrival is estimated from the lead time and the route.")}</p>}
      <form className="eta-form" onSubmit={save}>
        <label>{t("Arrives on")}<input type="date" name="eta" required defaultValue={i.shipped_eta || ""} /></label>
        <label>{t("Note")}<input name="note" maxLength={200} placeholder={t("e.g. supplier confirmed by phone")} /></label>
        <button className="sm" disabled={busy}><Icon name="calendar" size={13} />{t("Update ETA")}</button>
      </form>
    </div>);
}
