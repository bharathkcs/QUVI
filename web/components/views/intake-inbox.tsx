"use client";
/** Intake inbox (TRACK03 Step 2): every email the connected mailbox brought in for this project, newest first. Bids
 *  matched to a package are filed automatically; the rest wait here for one click: Assign to package, or Ignore. */
import Link from "next/link";
import { useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import type { PackageRow } from "@/lib/models";
import { Icon } from "../icons";
import { Column, DataTable, Hi } from "../table";
import { Chip, Empty, PageHead, useFmtDate } from "../ui";
import { GmailConnectCard } from "./gmail-connect";

export interface InboxAttachment { name: string; kind: string; size: number; read: boolean }
export interface InboxEmail {
  id: string; sender: string; subject: string; received_at: string; status: string; package_code: string | null;
  note: string | null; excerpt: string; attachments: InboxAttachment[]; bid: { id: string; vendor: string; version: number } | null;
}

const STATUS: Record<string, [string, string]> = {
  filed: ["Filed", "ok"], needs_answer: ["Which package?", "warn"], ignored: ["Ignored", "grey"], unreadable: ["Unreadable", "bad"],
  reply: ["Reply to a question", "info"], not_a_bid: ["Not a bid", "grey"], shipping: ["Shipping notice", "info"],
};

function useColumns(): Column<InboxEmail>[] {
  const { t } = useApp();
  const fmt = useFmtDate();
  return [
    { key: "at", header: t("Received"), sort: (e) => e.received_at, cell: (e) => <span className="nowrap">{fmt(e.received_at)}</span> },
    { key: "from", header: t("From"), sort: (e) => e.sender, filter: (e) => e.sender, cell: (e, q) => <Hi text={e.sender} q={q} /> },
    { key: "subj", header: t("Subject"), sort: (e) => e.subject, cell: (e, q) => <b className="strong"><Hi text={e.subject} q={q} /></b> },
    { key: "pkg", header: t("Package"), sort: (e) => e.package_code || "", filter: (e) => e.package_code || t("Which package?"),
      cell: (e) => e.package_code || <span className="muted">{t("Which package?")}</span> },
    { key: "att", header: t("Files"), align: "right", sort: (e) => e.attachments.length, cell: (e) => e.attachments.length },
    { key: "st", header: t("Status"), sort: (e) => e.status, filter: (e) => t((STATUS[e.status] || [e.status])[0]),
      cell: (e) => { const [label, tone] = STATUS[e.status] || [e.status, "grey"]; return <Chip label={t(label)} cls={tone} />; } },
  ];
}

function AssignForm({ e, packages, reload }: { e: InboxEmail; packages: PackageRow[]; reload: () => void }) {
  const { t, toast } = useApp();
  const [busy, setBusy] = useState(false);
  const guess = e.sender.split("@")[1]?.split(".")[0] || "";
  const submit = async (ev: React.FormEvent<HTMLFormElement>) => {
    ev.preventDefault();
    const f = new FormData(ev.currentTarget);
    setBusy(true);
    try {
      await api(`/emails/${e.id}/assign`, { method: "POST", body: { package_id: String(f.get("package_id")), vendor_name: String(f.get("vendor_name")).trim() } });
      toast(t("Filed as a bid."), "ok"); reload();
    } catch (er) { toast(errorText(er), "bad"); } finally { setBusy(false); }
  };
  const ignore = async () => {
    try { await api(`/emails/${e.id}/ignore`, { method: "POST" }); toast(t("Email ignored."), "ok"); reload(); } catch (er) { toast(errorText(er), "bad"); }
  };
  return (
    <form className="iv-form inbox-assign" onSubmit={submit}>
      <div className="grid g2 u-gap-12">
        <label>{t("Package")}<select name="package_id" required defaultValue="">
          <option value="" disabled>{t("Choose a package")}</option>
          {packages.map((p) => <option key={p.id} value={p.id}>{p.code} · {p.title}</option>)}</select></label>
        <label>{t("Supplier name")}<input name="vendor_name" required maxLength={120} defaultValue={guess} /></label></div>
      <div className="row u-gap-8"><button disabled={busy}><Icon name="check" size={14} />{t("Assign to package")}</button>
        <button type="button" className="ghost" onClick={ignore}>{t("Ignore")}</button></div>
    </form>);
}

function EmailDetail({ e, packages, reload }: { e: InboxEmail; packages: PackageRow[]; reload: () => void }) {
  const { t } = useApp();
  return (
    <div className="inbox-detail">
      {e.note && <p className="small">{e.note}</p>}
      {e.excerpt && <p className="small muted inbox-excerpt">{e.excerpt}</p>}
      {e.attachments.length > 0 && <ul className="inbox-files">{e.attachments.map((a) => (
        <li key={a.name}><Icon name="file" size={13} />{a.name} <span className="small muted">· {Math.ceil(a.size / 1024)} KB · {t(a.read ? "read" : "not read: open it yourself")}</span></li>))}</ul>}
      {e.bid && <p className="small">{t("Filed as")} <b>{e.bid.vendor}</b>, {t("version")} {e.bid.version}.</p>}
      {e.status === "needs_answer" && <AssignForm e={e} packages={packages} reload={reload} />}
    </div>);
}

export function IntakeInboxView() {
  const { project, t } = useApp();
  const pid = project?.id || "";
  const [rows, err, reload] = useLoad(() => api<InboxEmail[]>(`/projects/${pid}/emails`), [pid]);
  const [packages] = useLoad(() => api<PackageRow[]>(`/projects/${pid}/packages`), [pid]);
  const columns = useColumns();
  const waiting = (rows || []).filter((e) => e.status === "needs_answer").length;
  return (
    <>
      <PageHead icon="mail" title={t("Intake inbox")} sub={t("Every email your connected mailbox brought in. Bids that name a package are filed by themselves; the rest wait here for you.")}
        facts={[{ label: t("Emails"), value: String(rows?.length ?? 0) }, { label: t("Waiting for you"), value: String(waiting) }]} />
      <GmailConnectCard />
      {err ? <Empty icon="alert" tone="bad" title={t("Could not load the inbox.")} hint={errorText(err)} /> :
        <section className="x-card">
          <DataTable rows={rows || []} columns={columns} rowKey={(e) => e.id} noun="emails" searchText={(e) => `${e.sender} ${e.subject} ${e.package_code || ""}`}
            searchPlaceholder={t("Search sender or subject")} initialSort={{ key: "at", dir: "desc" }}
            expand={(e) => <EmailDetail e={e} packages={packages || []} reload={reload} />}
            empty={<Empty icon="mail" tone="info" title={t("No emails yet.")}
              hint={t("Connect the purchase mailbox in Settings → Connections. Ask suppliers to put the package reference (for example RFQ-TRF-01) in the subject.")}
              action={<Link className="btn ghost sm" href="/settings/">{t("Open Settings")}</Link>} />} />
        </section>}
    </>);
}
