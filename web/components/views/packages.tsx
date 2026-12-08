"use client";
/** Packages & bids: the list (filters, cards or table) and the package page (profile-style header, then Overview,
 *  Compare & award, Bids & suppliers, Invitations, Questions and Documents tabs). */
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp, useLoad } from "@/lib/app";
import type { BidsResponse, Clarification, LevelingEnvelope, PackageRow, PendingDecision, VendorRow } from "@/lib/models";
import type { PackageAnswer } from "@/lib/types";
import { useAssistant } from "../assistant";
import { Icon } from "../icons";
import { Empty, ErrorCard, Skeleton } from "../ui";
import { PageTitle } from "../x";
import { FilesTab, TabDef, Tabs } from "./extra";
import { QuestionsTab } from "../packages/questions";
import { Leveling } from "./leveling";
import { BidsPanel, InvitePanels } from "./package-panels";
import { loadSummaries, NOT_COMPARED, PackageSummary } from "../packages/pkg-data";
import { FilterSelects, NO_FILTERS, StageTabs, PackageTable, useFiltered, useListState } from "../packages/pkg-list";
import { PackageData, PackageHero } from "../packages/pkg-hero";
import { OverviewTab } from "../packages/pkg-overview";

function NewPackageForm({ onCreated }: { onCreated: () => void }) {
  const { t, project, toast } = useApp();
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const create = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault(); const f = e.currentTarget; setBusy(true);
    try { const np = await api<{ id?: string }>(`/projects/${project?.id ?? ""}/packages`, { method: "POST", body: Object.fromEntries(new FormData(f)) });
      f.reset(); onCreated(); toast(t("Package created.")); if (np?.id) router.push(`/package/?id=${np.id}`); }
    catch (er) { toast(errorText(er), "bad"); } finally { setBusy(false); }
  };
  return (
    <form className="x-card pk-new" onSubmit={create}>
      <div className="form-head"><span className="ptile accent"><Icon name="plus" size={16} /></span><div><h2>{t("New package")}</h2>
        <p className="small muted">{t("Give it a short code and say what you are buying. You can invite suppliers next.")}</p></div></div>
      <div className="grid g3"><label>{t("Code")}<input name="code" required pattern="[A-Za-z0-9\-]+" placeholder="SWG-02" autoFocus title={t("Letters, numbers and dashes")} />
        <span className="hint">{t("Letters, numbers and dashes, e.g. SWG-02")}</span></label>
        <label>{t("What are you buying?")}<input name="title" required placeholder="LV switchgear" /></label><label>{t("Category")}<input name="category" defaultValue="switchgear" /></label></div>
      <button disabled={busy}>{t("Create package")}</button></form>
  );
}

function usePackages() {
  const { project } = useApp();
  const [ps, err, reload] = useLoad(() => api<PackageRow[]>(`/projects/${project?.id ?? ""}/packages`), [project?.id]);
  const [sums] = useLoad(() => (ps ? loadSummaries(ps) : Promise.resolve({} as Record<string, PackageSummary>)), [ps]);
  return { ps, err, reload, sums: sums || {} };
}

export function PackagesView() {
  const { t } = useApp();
  const { ps, err, reload, sums } = usePackages();
  const { f, setF } = useListState();
  const rows = useFiltered(ps || [], f);
  const [adding, setAdding] = useState(() => typeof window !== "undefined" && new URLSearchParams(location.search).get("new") === "1");
  if (err) return <ErrorCard err={err} retry={reload} />;
  if (!ps) return <Skeleton rows={1} height={260} />;
  return (
    <>
      <PageTitle title={t("Packages & bids")}
        sub={t("Invite suppliers, compare their bids on the same basis, then award.")}
        actions={<button onClick={() => setAdding(!adding)} aria-expanded={adding}><Icon name={adding ? "close" : "plus"} size={15} />{t(adding ? "Cancel" : "New package")}</button>} />
      {adding && <NewPackageForm onCreated={() => { setAdding(false); reload(); }} />}
      {ps.length === 0 ? <div className="x-card"><Empty icon="package" tone="grey" title={t("No packages yet.")} hint={t("Create one to invite suppliers.")}
        action={<button className="sm" onClick={() => setAdding(true)}><Icon name="plus" size={14} />{t("New package")}</button>} /></div> :
        <section className="x-card pk-list" aria-label={t("Packages")}>
          <StageTabs ps={ps} f={f} set={setF} />
          <PackageTable rows={rows} sums={sums} onClear={() => setF(NO_FILTERS)} toolbar={<FilterSelects ps={ps} f={f} set={setF} />} />
        </section>}
    </>);
}

const settle = <T,>(p: Promise<T>): Promise<T | null> => p.catch(() => null);

function usePackageData(id: string) {
  const { project, tick } = useApp();
  return useLoad(async () => {
    const pid = project?.id ?? "";
    const [p, bids, vendors, clar, dec] = await Promise.all([api<PackageRow>(`/packages/${id}`), api<BidsResponse>(`/packages/${id}/bids`), api<VendorRow[]>(`/packages/${id}/vendors`),
      api<Clarification[]>(`/packages/${id}/clarifications`), api<PendingDecision[]>(`/decisions/pending?project_id=${pid}`)]);
    const compared = !NOT_COMPARED.has(p.status);
    const [lev, answer] = compared ? await Promise.all([settle(api<LevelingEnvelope>(`/packages/${id}/leveling`)), settle(api<PackageAnswer>(`/packages/${id}/answer`))]) : [null, null];
    return { p, bids, vendors, clar, dec, lev, answer } as PackageData;
  }, [id, tick]);
}

interface TabsProps { id: string; d: PackageData; reload: () => void }

function CompareTab({ id, d }: TabsProps) {
  const { t } = useApp();
  if (!d.lev) return <div className="x-card"><Empty icon="scale" tone="grey" title={t("No comparison yet.")} hint={t("Bids are compared automatically once they are opened after the deadline.")} /></div>;
  const emails = Object.fromEntries(d.bids.tracker.map((x) => [x.vendor, x.email]));
  return <div className="x-stack"><Leveling pkgId={id} lev={d.lev} vendors={d.vendors} emails={emails} subject={`${d.p.code} ${d.p.title}`} reference={d.p.rfq_ref} /></div>;
}

function PackageTabs({ id, d, reload }: TabsProps) {
  const { t, toast, feature } = useApp();
  const { bids, clar } = d;
  const call = async (fn: () => Promise<unknown>, msg?: string) => { try { await fn(); if (msg) toast(t(msg), "ok"); reload(); } catch (e) { toast(errorText(e), "bad"); } };
  const emails = Object.fromEntries(bids.tracker.map((x) => [x.vendor, x.email]));
  const who = [...new Set([...bids.tracker.map((x) => x.vendor), ...d.vendors.map((v) => v.name)])];
  const tabs: TabDef[] = [["overview", t("Overview"), <OverviewTab key="overview" id={id} d={d} reload={reload} />, "home"]];
  if (feature("bid_links")) tabs.push(["invite", t("Invitations"), <InvitePanels key="invite" id={id} p={d.p} bids={bids} call={call} />, "send", bids.tracker.length]);
  tabs.push(["bids", t("Bids & suppliers"), <BidsPanel key="bids" id={id} p={d.p} bids={bids} vendors={d.vendors} lev={d.lev} call={call} />, "users", bids.bids.length]);
  tabs.push(["compare", t("Compare & award"), <CompareTab key="compare" id={id} d={d} reload={reload} />, "scale"]);
  tabs.push(["questions", t("Questions"), <QuestionsTab key="questions" pkgId={id} clar={clar} invited={who} onChange={reload}
    drafts={d.lev?.result.clarification_drafts ?? []} emails={emails} subject={`${d.p.code} ${d.p.title}`} reference={d.p.rfq_ref} />, "ask", clar.filter((c) => !c.answer).length]);
  tabs.push(["files", t("Documents"), <FilesTab key="files" pkgId={id} code={d.p.code} lev={d.lev} />, "file"]);
  return <Tabs tabs={tabs} />;
}

export function PackageView({ id }: { id: string }) {
  const { setSubject } = useAssistant();
  const [d, err, reload] = usePackageData(id);
  useEffect(() => { if (d?.p) setSubject(d.p.code, { title: d.p.title, vendors: d.vendors.map((v) => v.name) }); }, [d?.p, d?.vendors, setSubject]);
  if (err) return <ErrorCard err={err} retry={reload} />;
  if (!d) return <Skeleton rows={2} height={200} />;
  return (
    <>
      <PackageHero d={d} />
      <PackageTabs id={id} d={d} reload={reload} />
    </>);
}
