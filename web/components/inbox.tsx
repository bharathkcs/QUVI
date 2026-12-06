"use client";
/** Pending decisions and open alerts: the nav badges and the bell. Best effort: a failure shows nothing. */
import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useApp } from "@/lib/app";
import { Icon } from "./icons";
import { Empty } from "./ui";

export interface Inbox { decisions: { id: string; type: string; subject: { summary?: string; package_code?: string } }[]; alerts: { id: string; status: string; severity: number; message: string }[] }
const EMPTY: Inbox = { decisions: [], alerts: [] };

export function useInbox(): Inbox {
  const { project, tick, feature } = useApp();
  const [fetched, setFetched] = useState<{ projectId: string; box: Inbox } | null>(null);
  const projectId = project?.id;
  useEffect(() => {
    if (!projectId) return;
    let live = true;
    Promise.all([
      api<Inbox["decisions"]>(`/decisions/pending?project_id=${projectId}`).catch(() => []),
      feature("global_watch") ? api<Inbox["alerts"]>(`/alerts?project_id=${projectId}`).catch(() => []) : Promise.resolve([]),
    ]).then(([d, a]) => { if (live) setFetched({ projectId, box: { decisions: d, alerts: a.filter((x) => x.status === "open") } }); });
    return () => { live = false; };
  }, [projectId, tick, feature]);
  return fetched && fetched.projectId === projectId ? fetched.box : EMPTY;
}

function BellList({ box, close }: { box: Inbox; close: () => void }) {
  const { t } = useApp();
  return (
    <ul className="pop-list">
      {box.decisions.map((d) => <li key={d.id}><Link href="/" onClick={close}><span className="ptile accent"><Icon name="scale" size={15} /></span>
        <span><div>{d.type === "award" ? `${t("Award decision")}: ${d.subject.package_code}` : d.subject.summary || t("Decision")}</div>
          <div className="d">{t("Waiting for your decision")}</div></span></Link></li>)}
      {box.alerts.slice(0, 6).map((a) => <li key={a.id}><Link href="/alerts/" onClick={close}>
        <span className={`ptile ${a.severity >= 8 ? "bad" : "warn"}`}><Icon name="alert" size={15} /></span>
        <span><div>{a.message.replace(/^Severity \d+:\s*/, "")}</div><div className="d">{t("Severity")} {a.severity}</div></span></Link></li>)}
    </ul>
  );
}

export function Bell({ box, open, setOpen }: { box: Inbox; open: boolean; setOpen: (v: boolean) => void }) {
  const { t } = useApp();
  const n = box.decisions.length + box.alerts.length;
  return (
    <>
      <button className="icon bell" aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(!open)}
        aria-label={`${t("Notifications")}${n ? `, ${n} ${t("new")}` : ""}`} title={t("Notifications")}>
        <Icon name="bell" />{n > 0 && <span className="dot" aria-hidden="true">{n > 9 ? "9+" : n}</span>}</button>
      {open && (
        <div className="pop" role="dialog" aria-label={t("Notifications")}>
          <div className="pop-head"><b>{t("Notifications")}</b>{n > 0 && <span className="chip warn">{n} {t("need attention")}</span>}</div>
          {n === 0 ? <Empty title={t("You're all caught up.")} hint={t("Decisions and alerts show up here.")} /> : <BellList box={box} close={() => setOpen(false)} />}
          <div className="pop-foot"><Link href="/alerts/" onClick={() => setOpen(false)}>{t("See all alerts")}</Link></div>
        </div>)}
    </>
  );
}
