"use client";
import { ReactNode, useMemo, useState } from "react";
import { api, errorText, store } from "@/lib/api";
import { Me, useApp, useLoad } from "@/lib/app";
import { useHash } from "@/lib/hooks";
import { Appearance, PaletteChoice, paletteLocked } from "@/lib/prefs";
import { colorsFor } from "@/lib/palettes";
import { PalettePicker } from "../palette-picker";
import { humanize } from "@/lib/humanize";
import { Icon, IconName } from "../icons";
import { Seg } from "../table";
import { Chip, ErrorCard, PageHead, Panel, Skeleton } from "../ui";
import { AccessSection } from "./access";
import { PreferencesCard } from "./extra";
import { GmailConnectCard } from "./gmail-connect";
import type { AiModels, Integrations, MailboxStatus, SettingsResponse } from "@/lib/models";

// ------------------------------------------------------------------ alerts (components/alerts)
export { AlertsView } from "../alerts/view";

// ------------------------------------------------------------------ settings
type Section = "profile" | "access" | "appearance" | "notifications" | "connections" | "ai" | "data";
const SECTIONS: [Section, string, IconName, string][] = [
  ["profile", "Profile", "users", "Name, language and theme"],
  ["access", "Sign-in and access", "shield", "Password, PIN and who can open this project"],
  ["appearance", "Appearance", "brush", "Colour, spacing, motion"],
  ["notifications", "Notifications", "bell", "How and when we tell you"],
  ["connections", "Connections", "link", "Email and SMS"],
  ["ai", "AI & privacy", "shield", "What the AI may do"],
  ["data", "Project data", "database", "Export or delete"],
];

function Row({ label, hint, wide, children }: { label: string; hint?: string; wide?: boolean; children: ReactNode }) {
  return <div className={wide ? "set-row set-wide" : "set-row"}><div className="set-l"><b>{label}</b>{hint && <span>{hint}</span>}</div><div className="set-c">{children}</div></div>;
}

function ProfileSection({ st }: { st: SettingsResponse }) {
  const { t, setMe, toast, lang, setLang } = useApp();
  return (
    <Panel icon="users" title={t("Profile")} sub={t("How you appear in decisions and the audit trail")}>
      <form id="prof" className="set-form" onSubmit={async (e) => {
        e.preventDefault(); const f = new FormData(e.currentTarget);
        try { const m = await api<Me>("/me", { method: "PATCH", body: { name: f.get("name"), theme: f.get("theme"), language: f.get("language"), phone: f.get("phone") || null } });
          setMe(m); if (m.language !== lang) await setLang(m.language); toast(t("Saved."), "ok"); } catch (er) { toast(errorText(er), "bad"); }
      }}>
        <Row label={t("Full name")} hint={t("Shown next to every decision you make")}><input name="name" defaultValue={st.profile.name} minLength={2} aria-label={t("Full name")} /></Row>
        <Row label={t("Email")} hint={t("Used to sign in. It cannot be changed here.")}><input defaultValue={st.profile.email} disabled aria-label={t("Email")} /></Row>
        <Row label={t("Mobile number")} hint={t("For urgent alerts by SMS or call")}>
          <input name="phone" defaultValue={st.profile.phone || ""} placeholder="+91…" aria-label={t("Mobile number")} /></Row>
        <Row label={t("Language")} hint={t("The language of menus and labels")}><select name="language" defaultValue={lang} aria-label={t("Language")}>
          <option value="en">English</option><option value="ta">தமிழ் (Tamil)</option><option value="hi">हिन्दी (Hindi)</option></select>
          <p className="small muted i18n-note" id="i18n-note">{t("Hindi and Tamil text is awaiting review by a native speaker.")}</p></Row>
        <Row label={t("Theme")} hint={t("Light or dark")}><select name="theme" defaultValue={st.profile.theme === "dark" ? "dark" : "light"} aria-label={t("Theme")}>
          <option value="light">{t("Light")}</option><option value="dark">{t("Dark")}</option></select></Row>
        <div className="set-actions"><button><Icon name="check" size={15} />{t("Save changes")}</button></div>
      </form>
    </Panel>);
}

function AppearanceSection() {
  const { t, appearance, setAppearance, rc } = useApp();
  const set = (p: Partial<Appearance>) => setAppearance({ ...appearance, ...p });
  const locked = paletteLocked(rc);
  const siteColors = colorsFor(String(rc["ui.palette"] ?? "quvi"), rc["ui.custom_colors"]);
  return (
    <Panel id="appearance" icon="brush" title={t("Appearance")} sub={t("Saved on this computer only. Changes apply straight away.")}>
      <div className="set-form">
        <Row wide label={t("Colour theme")}
          hint={locked ? t("Your admin has set the colours for everyone.") : t("Recolours buttons, highlights and the brand band on every page")}>
          <PalettePicker label={t("Colour theme")} value={locked ? "site" : appearance.palette} disabled={locked} t={t}
            onChange={(k) => set({ palette: k as PaletteChoice })} custom={appearance.custom} onCustom={(custom) => set({ custom, palette: "custom" })}
            site={{ label: t("Site colours (set by your admin)"), colors: siteColors }} /></Row>
        <Row label={t("Spacing")} hint={t("Compact fits more rows on the screen")}>
          <Seg label={t("Spacing")} value={appearance.density} onChange={(density) => set({ density })}
            items={[{ key: "comfortable", label: t("Comfortable") }, { key: "compact", label: t("Compact") }]} /></Row>
        <Row label={t("Animations")} hint={t("Turn off if movement on screen is distracting")}>
          <Seg label={t("Animations")} value={appearance.motion} onChange={(motion) => set({ motion })} items={[{ key: "full", label: t("On") }, { key: "reduced", label: t("Off") }]} /></Row>
      </div>
    </Panel>);
}

function NotificationsSection() {
  const { t, me, setMe, toast } = useApp();
  const ch: string[] = me?.notify_channels || [];
  const CH: [string, string, string][] = [["dashboard", "In the app", "The bell at the top of every page"],
    ["email", "Email", "To your sign-in address"], ["sms", "SMS", "To your mobile number, for critical alerts"]];
  return (
    <>
      <Panel icon="bell" title={t("How we tell you")} sub={t("Choose where alerts are sent")}>
        <form id="channels" className="set-form" onSubmit={async (e) => {
          e.preventDefault(); const f = new FormData(e.currentTarget);
          try { setMe(await api("/me", { method: "PATCH", body: { notify_channels: f.getAll("ch") } })); toast(t("Saved."), "ok"); } catch (er) { toast(errorText(er), "bad"); }
        }}>
          {CH.map(([k, label, hint]) => <Row key={k} label={t(label)} hint={t(hint)}><label className="switch">
            <input type="checkbox" name="ch" value={k} defaultChecked={ch.includes(k)} aria-label={t(label)} /><span /></label></Row>)}
          <div className="set-actions"><button><Icon name="check" size={15} />{t("Save channels")}</button></div>
        </form>
      </Panel>
      <Panel icon="filter" tone="info" title={t("When we tell you")} sub={t("Filter out minor alerts and set quiet hours")}><PreferencesCard /></Panel>
    </>);
}

/** Connect the purchase mailbox (IMAP, read-only). Bid emails are then read every two minutes and filed under the right
 *  package when the subject carries its reference (e.g. RFQ-TRF-01) and the sender is an invited supplier. */
function mailboxHint(st: MailboxStatus | null | undefined, t: (s: string) => string): string {
  if (st?.error) return st.error;
  if (!st?.last_checked_at) return t("Bid emails are read automatically (read-only). First check within two minutes.");
  const at = new Date(st.last_checked_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return `${t("Last checked")} ${at}, ${st.last_read ?? 0} ${t("emails read")}.`;
}

function MailboxForm({ account, status, reload }: { account?: string | null; status?: MailboxStatus | null; reload: () => void }) {
  const { t, toast } = useApp();
  const [open, setOpen] = useState(!account);
  const [busy, setBusy] = useState(false);
  const submit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault(); const f = new FormData(e.currentTarget); setBusy(true);
    try {
      await api("/integrations/imap", { method: "POST", body: { host: String(f.get("host")), user: String(f.get("user")), password: String(f.get("password")), folder: "INBOX" } });
      toast(t("Mailbox connected. New bid emails are read every two minutes."), "ok"); setOpen(false); reload();
    } catch (er) { toast(errorText(er), "bad"); } finally { setBusy(false); }
  };
  if (!open) return (
    <Row label={t("Purchase mailbox")} hint={mailboxHint(status, t)}><span className="row nowrap u-gap-8">
      <Chip label={account || t("Connected")} cls={status?.error ? "bad" : "ok"} />
      <button className="ghost sm" onClick={() => setOpen(true)}>{t(status?.error ? "Reconnect" : "Change")}</button></span></Row>);
  return (
    <form className="mbx-form" onSubmit={submit}>
      <b>{t("Connect your purchase mailbox")}</b>
      <p className="small muted">{t("QUVI reads new emails (never sends or deletes). Put the package reference, e.g. RFQ-TRF-01, in your RFQ subject so replies are matched. For Gmail: turn on IMAP and use an app password.")}</p>
      <div className="grid g3 u-gap-12">
        <label>{t("Mail server")}<input name="host" required defaultValue="imap.gmail.com" /></label>
        <label>{t("Email address")}<input name="user" type="email" required placeholder="purchase@yourcompany.com" defaultValue={account || ""} /></label>
        <label>{t("App password")}<input name="password" type="password" required autoComplete="off" /></label></div>
      <div><button disabled={busy}><Icon name="link" size={14} />{busy ? t("Checking the mailbox…") : t("Connect mailbox")}</button></div>
    </form>);
}

function ConnectionsSection({ ig, reload }: { ig: Integrations; reload: () => void }) {
  const { t, toast } = useApp();
  const rows: [string, string, boolean, string | null][] = [
    ...Object.entries(ig.email || {}).filter(([k]) => k !== "gmail").map(([k, v]) => [`${humanize(k)} ${t("mailbox")}`, t("Reads bid emails sent to your purchase inbox"),
      !!v.connected, k !== "imap" ? k : null] as [string, string, boolean, string | null]),
    [t("Outgoing email"), t("Sends invitations and alerts"), !!ig.smtp_configured, null],
    [t("SMS and phone calls"), t("Sends critical alerts to mobiles"), !!ig.twilio_configured, null]];
  return (<>
    <GmailConnectCard />
    <Panel icon="link" tone="info" title={t("Connections")} sub={t("Mailbox access is read-only. The app never sends from your mailbox.")}
      extra={<button className="ghost sm" id="testalert"
        onClick={async () => { try { await api("/integrations/test-alert", { method: "POST" }); toast(t("Test alert sent."), "ok"); } catch (e) { toast(errorText(e), "bad"); } }}>
        <Icon name="bell" size={14} />{t("Send a test alert")}</button>}>
      <div className="set-form">{rows.map(([label, hint, ok, oauth]) => (
        <Row key={label} label={label} hint={hint}><span className="row nowrap u-gap-8">
          <Chip label={ok ? t("Connected") : oauth ? t("Not connected") : t("Kept in outbox (not sent)")} cls={ok ? "ok" : "grey"} />
          {!ok && oauth && <button className="ghost sm" data-oauth={oauth}
            onClick={async () => { try { location.href = (await api<{ authorize_url: string }>(`/integrations/${oauth}/connect`)).authorize_url; } catch (e) { toast(errorText(e), "bad"); } }}>{t("Connect")}</button>}</span>
            </Row>))}</div>
      <MailboxForm account={ig.imap_account} status={ig.imap_status} reload={reload} />
    </Panel></>);
}

function AiSection({ ai }: { ai?: AiModels }) {
  const { t } = useApp();
  const llm = !!ai?.llm_configured;
  return (
    <Panel icon="shield" tone="ok" title={t("AI & privacy")} sub={t("How AI is used for your projects.")}>
      <div className="set-form">
        <Row label={t("AI mode")} hint={llm ? t("An AI model reads documents and writes answers") : t("Fixed rules only. Nothing is sent to an AI provider.")}>
          <Chip label={llm ? t("AI model on") : t("Rules only")} cls={llm ? "info" : "ok"} /></Row>
        <Row label={t("Who decides")} hint={t("The AI recommends. Only a person can award, and their name is recorded.")}><Chip label={t("Always a person")} cls="ok" /></Row>
        <Row label={t("Assistant permissions")} hint={t("The assistant can read and explain. It cannot change or delete anything.")}><Chip label={t("Read only")} cls="ok" /></Row>
        <Row label={t("Monthly AI spending cap")} hint={t("At the cap the app switches to rules only")}><b>{ai?.budget_usd ? `USD ${ai.budget_usd}` : t("None")}</b></Row>
      </div>
    </Panel>);
}

function DataSection({ st }: { st: SettingsResponse }) {
  const { t, project, feature, toast, reloadProjects, confirm } = useApp();
  if (!project) return <Panel icon="database" tone="grey" title={t("Project data")}><p className="muted">{t("No project selected.")}</p></Panel>;
  const delProject = async () => {
    const ok = await confirm({ title: t("Delete this project?"), danger: true, confirmLabel: t("Delete project"),
      body: <>{t("This removes")} <b>{project.name}</b> {t("and all its documents. This cannot be undone.")}</> });
    if (!ok) return;
    try { await api(`/projects/${project.id}`, { method: "DELETE" }); store.set("pd_project", ""); await reloadProjects(); location.href = "/"; // eslint-disable-line @next/next/no-location-assign-relative-destination -- full reload after delete; static export has no basePath
 }
    catch (e) { toast(errorText(e), "bad"); }
  };
  return (
    <>
      <Panel icon="database" tone="grey" title={t("Project data")} sub={project.name}>
        <div className="set-form">
          <Row label={t("Download everything")} hint={t("All documents, comparisons and decisions in one ZIP file")}>
            {feature("project_export") ? <a className="btn ghost sm" href={`/api/v1/projects/${project.id}/export`}>
              <Icon name="download" size={14} />{t("Export project")}</a> : <span className="muted">{t("Not available")}</span>}</Row>
          <Row label={t("App version")}><span className="muted">{st.about.app_version}</span></Row>
        </div>
      </Panel>
      <div className="card danger-zone"><div><b>{t("Delete this project")}</b><div className="small muted">{t("Removes the project, its documents and decisions. This cannot be undone.")}</div></div>
        <button className="danger" id="delp" onClick={delProject}>{t("Delete project")}</button></div>
    </>);
}

/** Back from Google's sign-in (/settings/?connected=gmail): open Connections. */
const cameFromSignIn = (): boolean => typeof window !== "undefined" && new URLSearchParams(window.location.search).has("connected");

export function SettingsView() {
  const { t } = useApp();
  const hash = useHash();
  const [picked, setSec] = useState<Section | null>(null);
  const sec: Section = picked ?? (hash === "appearance" ? "appearance" : hash === "connections" || cameFromSignIn() ? "connections" : "profile");
  const [d, err, reload] = useLoad(async () => { const [st, ig] = await Promise.all([api<SettingsResponse>("/settings"), api<Integrations>("/integrations")]); return { st, ig }; }, []);
  const body = useMemo(() => {
    if (!d) return null;
    return sec === "profile" ? <ProfileSection st={d.st} /> : sec === "access" ? <AccessSection /> : sec === "appearance" ? <AppearanceSection /> : sec === "notifications" ? <NotificationsSection />
      : sec === "connections" ? <ConnectionsSection ig={d.ig} reload={reload} /> : sec === "ai" ? <AiSection ai={d.st.ai_models} /> : <DataSection st={d.st} />;
  }, [d, sec, reload]);
  if (err) return <ErrorCard err={err} retry={reload} />;
  return (
    <><PageHead icon="settings" title={t("Settings")} sub={t("Your profile, how the app looks, how you are notified, and your project data.")} />
      {!d ? <Skeleton rows={2} height={220} /> : (
        <div className="settings">
          <nav className="set-nav card" aria-label={t("Settings sections")}>{SECTIONS.map(([k, label, icon, hint]) => (
            <button key={k} type="button" className={sec === k ? "on" : ""} aria-current={sec === k ? "page" : undefined} onClick={() => setSec(k)}>
              <span className={`ptile ${sec === k ? "accent" : "grey"}`}><Icon name={icon} size={15} /></span><span className="grow"><b>{t(label)}</b><span>{t(hint)}</span></span></button>))}</nav>
          <div className="set-body">{body}</div>
        </div>)}
    </>);
}
