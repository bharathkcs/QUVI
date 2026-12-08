"use client";
/** Console page "Gmail connect": switch the feature on or off for everyone, save the Google client id and secret, and
 *  see the address to register at Google. Users then get a "Connect your Gmail" card in Settings → Connections. */
import { useState } from "react";
import { useApp, useLoad } from "@/lib/app";
import { adminApi, Card, Chip, PageHead, useAdmin } from "./common";

interface GmailSetup { on: boolean; configured: boolean; secrets: { name: string; state: string }[]; redirect_uri: string;
  google_console_url: string; past_days: number; connected_mailboxes: number }

function SecretField({ name, state, reload }: { name: string; state: string; reload: () => void }) {
  const { readOnly } = useAdmin();
  const { toast } = useApp();
  const [val, setVal] = useState("");
  const label = name === "GOOGLE_CLIENT_ID" ? "Google client ID" : "Google client secret";
  const save = async () => {
    try { await adminApi(`/secrets/${name}`, { method: "PUT", body: { value: val.trim() } }); setVal(""); toast(`${label} saved.`, "ok"); reload(); }
    catch (e) { toast(e instanceof Error ? e.message : String(e), "bad"); }
  };
  return (<label>{label} <Chip tone={state === "saved" ? "ok" : "bad"}>{state}</Chip>
    <div className="row"><input type={name.endsWith("SECRET") ? "password" : "text"} autoComplete="off" value={val} disabled={readOnly}
      placeholder={state === "saved" ? "Saved — paste to replace" : "Paste it here"} onChange={(e) => setVal(e.target.value)} aria-label={label} />
      <button type="button" disabled={readOnly || !val.trim()} onClick={save}>Save</button></div></label>);
}

function Steps({ g }: { g: GmailSetup }) {
  const { toast } = useApp();
  return (<ol className="gm-steps">
    <li>Open <a href={g.google_console_url} target="_blank" rel="noreferrer">Google Cloud → APIs &amp; Services → Credentials</a> (any Google account; it is free).</li>
    <li>Create a project, then enable the <b>Gmail API</b>.</li>
    <li>OAuth consent screen: choose <b>External</b>, leave it in <b>Testing</b>, and add each person who will connect as a <b>test user</b> (up to 100). No Google review and no payment is needed in Testing.</li>
    <li>Create an <b>OAuth client ID</b> of type <b>Web application</b> and add this <b>Authorised redirect URI</b>:
      <div className="row gm-uri"><code>{g.redirect_uri}</code>
        <button type="button" className="ghost" onClick={() => { void navigator.clipboard.writeText(g.redirect_uri); toast("Copied.", "ok"); }}>Copy</button></div></li>
    <li>Paste the client ID and secret below, then switch the feature on.</li>
  </ol>);
}

export function GmailAdmin() {
  const { readOnly, setKey } = useAdmin();
  const [g, err, reload] = useLoad(() => adminApi<{ gmail: GmailSetup }>("/ai/setup").then((d) => d.gmail), []);
  const [days, setDays] = useState<string | null>(null);
  if (err) return <p className="err">Could not load the Gmail settings.</p>;
  if (!g) return <p className="muted">Loading…</p>;
  return (<><PageHead title="Gmail connect" sub="Let people connect their Gmail so QUVI reads supplier emails by itself. Read-only; only supplier mail is kept." />
    <Card><div className="aic-master">
      <div><h2>Connect your Gmail</h2><p className="muted small">{g.on ? "On: people see a Connect your Gmail card in Settings → Connections." : "Off: the card is hidden and connected mailboxes are not read."}
        {" "}{g.connected_mailboxes} mailbox{g.connected_mailboxes === 1 ? "" : "es"} connected.</p></div>
      <Chip tone={g.on ? (g.configured ? "ok" : "warn") : "grey"}>{g.on ? (g.configured ? "On" : "On — keys missing") : "Off"}</Chip>
      <label className="switch"><input type="checkbox" checked={g.on} disabled={readOnly} aria-label="Connect your Gmail on for everyone"
        onChange={async (e) => { await setKey("features.gmail_connect", e.target.checked); reload(); }} /><span /></label></div></Card>
    <Card title="One-time Google set-up (about 15 minutes)"><Steps g={g} />
      <div className="grid g2">{g.secrets.map((s) => <SecretField key={s.name} name={s.name} state={s.state} reload={reload} />)}</div></Card>
    <Card title="Reading">
      <label>Read supplier emails from the past (days)
        <div className="row"><input type="number" min={0} max={365} value={days ?? String(g.past_days)} disabled={readOnly} onChange={(e) => setDays(e.target.value)} aria-label="Past days to read" />
          <button type="button" className="ghost" disabled={readOnly || days == null} onClick={async () => { if (await setKey("intake.gmail_backfill_days", Number(days) || 0)) { setDays(null); reload(); } }}>Save</button></div></label>
      <p className="small muted">QUVI first reads this many past days in small batches (a few minutes for a busy mailbox), then every new email as it arrives.
        Only supplier mail (quotes, RFQs, orders, invoices, delivery updates, invited suppliers) is kept; everything else is skipped and not stored.
        In Google&apos;s Testing mode each person must sign in again every 7 days; the app tells them when.</p></Card></>);
}
