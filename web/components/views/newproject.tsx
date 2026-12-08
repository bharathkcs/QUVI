"use client";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, beacon, errorText, store } from "@/lib/api";
import { runJob } from "@/lib/jobs";
import { useApp } from "@/lib/app";
import type { Proposals } from "@/lib/models";
import { Icon, IconName } from "../icons";
import { FilePicker } from "../file-picker";
import { Chip, PageHead, Panel } from "../ui";

type Ticks = Record<string, boolean>;
const STEPS = ["Project details", "Upload files", "Confirm setup"];
const TITLES = ["Start a new project", "Upload project files", "Review what we found"];
const SUBS = ["Name it and say where the site is.", "Add the specifications (PDF) and the procurement log or schedule (CSV).", "Untick anything you do not want created."];

function StepHead({ step }: { step: number }) {
  const { t } = useApp();
  return (
    <PageHead overline={t("New project")} title={t(TITLES[step])} sub={t(SUBS[step])}
      below={<ol className="steps">{STEPS.map((s, i) => <li key={s} className={i < step ? "on" : i === step ? "now" : ""}>{t(s)}</li>)}</ol>} />
  );
}

/** Step 3: the site country sets the currency and time zone (both stay editable). Not stored: only the defaults. */
const COUNTRY_DEFAULTS: Record<string, [string, string]> = {
  India: ["INR", "Asia/Kolkata"], "United States": ["USD", "America/Chicago"], "United Kingdom": ["GBP", "Europe/London"],
  "United Arab Emirates": ["AED", "Asia/Dubai"], Singapore: ["SGD", "Asia/Singapore"], Germany: ["EUR", "Europe/Berlin"],
  Australia: ["AUD", "Australia/Sydney"], Canada: ["CAD", "America/Toronto"],
};

function DetailsStep({ onCreated }: { onCreated: (id: string) => void }) {
  const { t, toast, reloadProjects } = useApp();
  const [busy, setBusy] = useState(false);
  const [money, setMoney] = useState<[string, string]>(COUNTRY_DEFAULTS.India);
  const create = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault(); const f = Object.fromEntries(new FormData(e.currentTarget)); delete f.site_country;
    setBusy(true);
    try { const p = await api<{ id: string }>("/projects", { method: "POST", body: f }); store.set("pd_project", p.id); await reloadProjects(); onCreated(p.id); }
    catch (er) { toast(errorText(er), "bad"); } finally { setBusy(false); }
  };
  return (
    <form className="card u-maxw-760" onSubmit={create}>
      <div className="grid g2"><label>{t("Project name")}<input name="name" required minLength={2} placeholder="Tower B substation" />
        </label><label>{t("Site city")}<input name="site_city" placeholder="Chennai" /></label>
        <label>{t("Site country")}<select name="site_country" defaultValue="India" onChange={(e) => setMoney(COUNTRY_DEFAULTS[e.target.value] || money)}>
          {Object.keys(COUNTRY_DEFAULTS).map((c) => <option key={c} value={c}>{t(c)}</option>)}</select></label>
        <label>{t("Currency")}<input name="currency" value={money[0]} maxLength={3} onChange={(e) => setMoney([e.target.value.toUpperCase(), money[1]])} /></label>
        <label>{t("Time zone")}<input name="timezone" value={money[1]} onChange={(e) => setMoney([money[0], e.target.value])} /></label></div>
      <button disabled={busy}>{t("Create project")} <Icon name="arrowRight" size={16} /></button></form>
  );
}

/** CSV files (schedule + procurement log) go together so their rows can be matched; every other file goes on its own. */
function uploadBatches(all: File[]): File[][] {
  const csv = all.filter((f) => f.name.toLowerCase().endsWith(".csv"));
  const rest = all.filter((f) => !f.name.toLowerCase().endsWith(".csv")).map((f) => [f]);
  return csv.length ? [csv, ...rest] : rest;
}

function UploadStep({ pid, onProposed }: { pid: string; onProposed: (p: Proposals, ticks: Ticks) => void }) {
  const { t, toast } = useApp();
  const [files, setFiles] = useState<File[]>([]);
  const [busy, setBusy] = useState(false);
  const [step, setStep] = useState("");
  const upload = async () => {
    const batches = uploadBatches(files);
    setBusy(true);
    try {
      let r: { proposals: Proposals } | null = null;
      for (const [i, batch] of batches.entries()) {   // one PDF per request: big uploads never hit the server time limit
        setStep(`${t("Reading")} ${i + 1} / ${batches.length}…`);
        const fd = new FormData(); batch.forEach((x) => fd.append("files", x));
        const res = await runJob(`/projects/${pid}/files`, { body: fd }, (s) => setStep(`${t("Reading")} ${i + 1} / ${batches.length}: ${t(s.step)}…`));
        r = res as unknown as { proposals: Proposals };
      }
      beacon("file_upload");
      if (r) onProposed(r.proposals, Object.fromEntries([...r.proposals.packages.map((k) => ["p:" + k.code, true]), ...r.proposals.items.map((i) => ["i:" + i.code, true])]));
    } catch (er) { toast(errorText(er), "bad"); } finally { setBusy(false); setStep(""); }
  };
  return (
    <div className="card u-maxw-760">
      <FilePicker files={files} onChange={setFiles} accept={[".pdf", ".csv"]} label="Project files" disabled={busy}
        hint="Specifications (PDF) and the schedule or procurement log (CSV). Pick them in one go or one at a time." />
      <div className="u-mt-14 row"><button disabled={busy || !files.length} onClick={upload}><Icon name="upload" size={15} />
        {busy ? step || t("Reading files…") : files.length ? `${t("Upload and propose")} (${files.length})` : t("Upload and propose")}</button></div></div>
  );
}

function ConfirmStep({ pid, prop, ticks, setTicks }: { pid: string; prop: Proposals; ticks: Ticks; setTicks: (t: Ticks) => void }) {
  const { t, toast } = useApp();
  const router = useRouter();
  const chosen = (prefix: string) => Object.keys(ticks).filter((k) => k.startsWith(prefix) && ticks[k]).map((k) => k.slice(2));
  const confirm = async () => {
    try { await api(`/projects/${pid}/proposals/confirm`, { method: "POST", body: { package_codes: chosen("p:"), item_codes: chosen("i:") } });
      toast(t("Project set up.")); router.push("/packages/"); } catch (er) { toast(errorText(er), "bad"); }
  };
  const flip = (k: string, on: boolean) => setTicks({ ...ticks, [k]: on });
  return (
    <div className="grid g2">
      <Panel icon="package" title={t("Proposed packages")} extra={<span className="pill">{prop.packages.length}</span>}>
        {prop.packages.map((k) => <label key={k.code} className="row">
          <input type="checkbox" checked={!!ticks["p:" + k.code]} onChange={(e) => flip("p:" + k.code, e.target.checked)} /> <b>{k.code}</b> {k.title} <span className="small muted">{k.source.filename} p.{k.source.page}</span></label>)}
      </Panel>
      <Panel icon="truck" title={t("Proposed equipment items")} extra={<span className="pill">{prop.items.length}</span>}>
        {prop.items.map((i) => <label key={i.code} className="row">
          <input type="checkbox" checked={!!ticks["i:" + i.code]} onChange={(e) => flip("i:" + i.code, e.target.checked)} /> <b>{i.code}</b> {i.name} {i.required_on_site
            ? <span className="small muted">{i.required_on_site}</span> : <Chip label={t("Date missing")} cls="warn" />} <span className="small muted">{i.source.file} row {i.source.row}</span></label>)}
      </Panel>
      {prop.questions.length > 0 && <div className="u-span-all">{prop.questions.map((q) => <p key={q.item_code} className="card warnbox">{q.question}</p>)}</div>}
      <div className="u-span-all"><button onClick={confirm}><Icon name="check" size={16} />{t("Create")}</button></div></div>
  );
}

const GUIDE: [IconName, string, string][] = [
  ["file", "Specifications (PDF)", "We read each clause so supplier documents can be checked against it."],
  ["calendar", "Schedule or procurement log (CSV)", "Gives each item its required-on-site date, so late deliveries are caught early."],
  ["package", "Packages and equipment", "Proposed for you from the files. You confirm before anything is created."],
];

function SetupGuide() {
  const { t } = useApp();
  return (
    <aside className="card setup-guide" aria-label={t("What to bring")}>
      <h2>{t("What to bring")}</h2>
      <ul>{GUIDE.map(([icon, title, sub], i) => (
        <li key={title}><span className={`ptile ${["accent", "teal", "violet"][i]}`}><Icon name={icon} size={16} /></span>
          <span><b>{t(title)}</b><span className="small muted">{t(sub)}</span></span></li>))}</ul>
      <p className="small muted">{t("Nothing is sent to suppliers and nothing is awarded until you confirm it.")}</p>
    </aside>);
}

export function NewProjectView() {
  const [pid, setPid] = useState<string | null>(null);
  const [prop, setProp] = useState<Proposals | null>(null);
  const [ticks, setTicks] = useState<Ticks>({});
  const step = !pid ? 0 : !prop ? 1 : 2;
  return (
    <>
      <StepHead step={step} />
      <div className="setup-layout"><div className="u-min0">
        {!pid && <DetailsStep onCreated={setPid} />}
        {pid && !prop && <UploadStep pid={pid} onProposed={(p, tk) => { setProp(p); setTicks(tk); }} />}
        {pid && prop && <ConfirmStep pid={pid} prop={prop} ticks={ticks} setTicks={setTicks} />}
      </div>{step < 2 && <SetupGuide />}</div>
    </>
  );
}
