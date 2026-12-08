"use client";
/** Settings → Connections: "Connect your Gmail". Tick to agree, then Google's own sign-in (Google asks for any code).
 *  After that QUVI reads supplier emails by itself: past days first, then every new email. Shown only when an
 *  administrator has switched it on in the admin console. */
import { useEffect, useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import { Icon } from "../icons";
import { Chip, Panel } from "../ui";

interface GmailMailbox { status: string; account?: string | null; connected_at?: string | null; last_checked_at?: string | null; error?: string | null;
  past_days?: number | null; past_done: boolean; looked: number; kept: number; skipped: number }
interface GmailStatus { feature_on: boolean; configured: boolean; past_days: number; consent_text: string; personal_note: string; mailbox: GmailMailbox | null }

const POLL_MS = 15000;
const time = (iso?: string | null) => (iso ? new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—");

function Connected({ m, onReconnect, onRemove }: { m: GmailMailbox; onReconnect: () => void; onRemove: () => void }) {
  const { t } = useApp();
  const needsSignIn = m.status !== "connected";
  return (<div className="gmc-on">
    <div className="gmc-head"><span className="ptile ok"><Icon name="mail" size={16} /></span>
      <div className="grow"><b>{m.account || t("Gmail")}</b><div className="small muted">{t("Connected")} {time(m.connected_at)} · {t("last checked")} {time(m.last_checked_at)}</div></div>
      <Chip label={needsSignIn ? t("Sign in again") : m.past_done ? t("Up to date") : t("Reading past emails…")} cls={needsSignIn ? "bad" : m.past_done ? "ok" : "info"} /></div>
    {needsSignIn && <div className="gmc-alert" role="alert">{m.error || t("Google ended the connection. Sign in again to keep reading supplier emails.")}</div>}
    <div className="gmc-stats">
      <div><b>{m.looked}</b><span>{t("emails looked at")}</span></div>
      <div className="ok"><b>{m.kept}</b><span>{t("supplier emails kept")}</span></div>
      <div><b>{m.skipped}</b><span>{t("other emails skipped (not stored)")}</span></div>
    </div>
    <p className="small muted">{t("Supplier emails appear in the Intake inbox; bids that name a package are filed into it by themselves.")}</p>
    <div className="row">{needsSignIn && <button type="button" onClick={onReconnect}><Icon name="refresh" size={14} />{t("Reconnect Gmail")}</button>}
      <a className="btn ghost" href="/inbox/">{t("Open Intake inbox")}</a>
      <button type="button" className="ghost" onClick={onRemove}>{t("Disconnect")}</button></div>
  </div>);
}

function Consent({ s, onConnect }: { s: GmailStatus; onConnect: () => void }) {
  const { t } = useApp();
  const [agree, setAgree] = useState(false);
  return (<div className="gmc-off">
    <p>{t("Connect your Gmail and QUVI reads your supplier emails by itself — quotes, bids, orders, invoices and delivery updates — and files them for you.")}</p>
    <ul className="gmc-points">
      <li>{t("Read-only: QUVI never sends, deletes or marks anything as read.")}</li>
      <li>{t("Only supplier emails are kept. Personal and other emails are skipped and not stored.")}</li>
      <li>{t("Reads the past")} {s.past_days} {t("days first, then every new email.")}</li>
    </ul>
    <div className="gmc-note"><Icon name="info" size={14} /><span><b>{t("Personal Gmail:")}</b> {t(s.personal_note)}</span></div>
    <label className="gmc-agree"><input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} /><span>{t(s.consent_text)}</span></label>
    {!s.configured && <p className="small muted">{t("Your administrator still needs to finish the Google set-up before you can connect.")}</p>}
    <button type="button" disabled={!agree || !s.configured} onClick={onConnect}><Icon name="mail" size={14} />{t("Connect Gmail")}</button>
  </div>);
}

export function GmailConnectCard() {
  const { t, toast, confirm } = useApp();
  const [s, , reload] = useLoad(() => api<GmailStatus>("/integrations/gmail"), []);
  const reading = !!s?.mailbox && !s.mailbox.past_done && s.mailbox.status === "connected";
  useEffect(() => { if (!reading) return; const id = setInterval(reload, POLL_MS); return () => clearInterval(id); }, [reading, reload]);
  if (!s || !s.feature_on) return null;
  const connect = async () => {
    try { location.href = (await api<{ authorize_url: string }>("/integrations/gmail/connect", { method: "POST", body: { agree: true } })).authorize_url; }
    catch (e) { toast(errorText(e), "bad"); }
  };
  const remove = async () => {
    if (!(await confirm({ title: t("Disconnect Gmail?"), body: t("QUVI stops reading your Gmail. Emails already filed stay where they are."), confirmLabel: t("Disconnect") }))) return;
    try { await api("/integrations/gmail", { method: "DELETE" }); toast(t("Gmail disconnected."), "ok"); reload(); } catch (e) { toast(errorText(e), "bad"); }
  };
  return (<Panel icon="mail" tone="ok" id="gmail-connect" title={t("Connect your Gmail")} sub={t("Supplier emails, read and filed without anyone forwarding them.")}>
    {s.mailbox ? <Connected m={s.mailbox} onReconnect={connect} onRemove={remove} /> : <Consent s={s} onConnect={connect} />}
  </Panel>);
}
