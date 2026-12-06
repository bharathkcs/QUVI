"use client";
/** Settings > Sign-in and access (W1): change password or PIN, and invite people to the project with a role. */
import { FormEvent, ReactNode, useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import { Icon } from "../icons";
import { Chip, ErrorCard, Panel, Skeleton } from "../ui";

type Member = { user_id: string; email: string; name: string; role: "owner" | "approver" | "viewer" };
const ROLE_HINT: Record<Member["role"], string> = {
  owner: "Can create projects, confirm awards and manage who has access",
  approver: "Can confirm awards",
  viewer: "Can look and ask, but cannot change anything",
};
const ROLE_LABEL: Record<Member["role"], string> = { owner: "Owner", approver: "Approver", viewer: "Viewer" };

function Row({ label, children }: { label: string; children: ReactNode }) {
  return <div className="set-row"><div className="set-l"><b>{label}</b></div><div className="set-c">{children}</div></div>;
}

function PasswordPanel() {
  const { t, toast } = useApp();
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    setBusy(true);
    try {
      await api("/auth/change-password", { method: "POST", body: { old_password: f.get("old"), new_password: f.get("new") } });
      form.reset(); toast(t("Password or PIN changed."), "ok");
    } catch (er) { toast(errorText(er), "bad"); } finally { setBusy(false); }
  };
  return (
    <Panel icon="shield" title={t("Change your password or PIN")} sub={t("Other devices are signed out when you change it.")}>
      <form className="set-form" id="pw-form" onSubmit={submit}>
        <Row label={t("Current password or PIN")}><input name="old" type="password" autoComplete="current-password" required aria-label={t("Current password or PIN")} /></Row>
        <Row label={t("New password or PIN")}><input name="new" type="password" autoComplete="new-password" minLength={4} required aria-label={t("New password or PIN")} /></Row>
        <div className="set-actions"><button disabled={busy}><Icon name="check" size={15} />{t("Change")}</button></div>
      </form>
    </Panel>);
}

function MembersPanel({ projectId }: { projectId: string }) {
  const { t, me, toast } = useApp();
  const [members, err, reload] = useLoad(() => api<Member[]>(`/projects/${projectId}/members`), [projectId]);
  const [busy, setBusy] = useState(false);
  if (err) return <ErrorCard err={err} retry={reload} />;
  if (!members) return <Skeleton rows={1} height={120} />;
  const isOwner = members.some((m) => m.user_id === me?.id && m.role === "owner");
  const invite = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const f = new FormData(form);
    if (busy) return;
    setBusy(true);
    try {
      await api(`/projects/${projectId}/members`, { method: "POST", body: { email: f.get("email"), role: f.get("role") } });
      form.reset(); toast(t("Invited."), "ok"); reload();
    } catch (er) { toast(errorText(er), "bad"); } finally { setBusy(false); }
  };
  const remove = async (m: Member) => {
    if (busy || !window.confirm(`${t("Remove")} ${m.name}?`)) return;
    setBusy(true);
    try { await api(`/projects/${projectId}/members/${m.user_id}`, { method: "DELETE" }); toast(t("Removed."), "ok"); reload(); }
    catch (er) { toast(errorText(er), "bad"); } finally { setBusy(false); }
  };
  return (
    <Panel icon="users" title={t("People with access")} sub={t("The owner can invite people by email. They must have signed in once first.")}>
      <ul className="member-list" aria-label={t("People with access")}>{members.map((m) => (
        <li key={m.user_id} className="set-row"><div className="set-l"><b>{m.name}</b><span>{m.email}</span></div>
          <div className="set-c"><Chip cls={m.role === "owner" ? "ok" : ""} label={t(ROLE_LABEL[m.role])} />
            <span className="small muted"> {t(ROLE_HINT[m.role])}</span>
            {isOwner && m.role !== "owner" && <button type="button" className="ghost sm" disabled={busy} onClick={() => remove(m)}>{t("Remove")}</button>}</div></li>))}</ul>
      {isOwner ? (
        <form className="set-form" id="invite-form" onSubmit={invite}>
          <Row label={t("Their email")}><input name="email" type="email" required autoComplete="off" aria-label={t("Their email")} /></Row>
          <Row label={t("Role")}><select name="role" defaultValue="viewer" aria-label={t("Role")}>
            <option value="approver">{t("Approver")}</option><option value="viewer">{t("Viewer")}</option></select></Row>
          <div className="set-actions"><button disabled={busy}><Icon name="plus" size={15} />{t("Invite")}</button></div>
        </form>) : <p className="small muted">{t("Only the project owner can invite people.")}</p>}
    </Panel>);
}

export function AccessSection() {
  const { t, project } = useApp();
  return (
    <>
      <PasswordPanel />
      {project ? <MembersPanel projectId={project.id} /> : <p className="small muted">{t("Load a project first to manage who has access.")}</p>}
    </>);
}
