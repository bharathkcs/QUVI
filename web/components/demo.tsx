"use client";
/** J-02: load the demo as a recorded run (replayed, no AI key) or live (rules only unless the server has a model).
 *  J-03: upload your own bid or datasheet; the hidden-text screen runs first and every flagged line is listed, with a
 *  red box on the page when its position is known. */
import { useRouter } from "next/navigation";
import { FormEvent, useState } from "react";
import { api, errorText, store } from "@/lib/api";
import { useApp } from "@/lib/app";
import { modeKey } from "@/lib/prefs";
import { DemoLoad, DemoUpload } from "@/lib/types";
import { EvidenceView } from "./evidence";
import { Icon } from "./icons";

export const UPLOAD_MAX_MB = 10;
const MB = 1024 * 1024;
/** Remembers which mode a project was loaded in, so the badge can say so (the server default may differ). */

export interface DemoProgress { stage: string; progress: number; elapsed: number }
interface DemoJob { job_id?: string; status: "running" | "done" | "failed"; stage?: string; progress?: number; elapsed_s?: number;
  project_id?: string; mode_label?: string; llm_mode?: string; error?: string }
const POLL_MS = 700;
const JOB_LIMIT_MS = 300_000;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** Follows a background demo job until it finishes, reporting progress; throws when it fails or takes too long. */
async function followJob(jobId: string, onProgress: (p: DemoProgress) => void): Promise<DemoJob> {
  const started = Date.now();
  while (Date.now() - started < JOB_LIMIT_MS) {
    const j = await api<DemoJob>(`/demo/jobs/${jobId}`);
    if (j.status === "done") return j;
    if (j.status === "failed") throw new Error(j.error || "The demo could not be set up. Try the sample project instead.");
    onProgress({ stage: j.stage || "", progress: j.progress ?? 0, elapsed: j.elapsed_s ?? 0 });
    await sleep(POLL_MS);
  }
  throw new Error("The live run is taking too long. Try the sample project instead.");
}

/** Loads the demo: "recorded" is an instant copy; "live" runs as a background job with a progress bar. */
export function useDemoLoader() {
  const { reloadProjects, toast } = useApp();
  const router = useRouter();
  const [busy, setBusy] = useState<"" | "recorded" | "live">("");
  const [progress, setProgress] = useState<DemoProgress | null>(null);
  const load = async (mode: "recorded" | "live") => {
    setBusy(mode); setProgress(null);
    try {
      let r = await api<DemoJob & Partial<DemoLoad>>(`/demo/load?mode=${mode}${mode === "live" ? "&background=true" : ""}`, { method: "POST" });
      if (r.job_id && r.status) r = await followJob(r.job_id, setProgress);
      const id = r.project_id as string;
      store.set("pd_project", id);
      store.set(modeKey(id), String(r.llm_mode ?? ""));
      await reloadProjects(); router.push("/");
    } catch (e) { toast(errorText(e), "bad"); setBusy(""); setProgress(null); }
  };
  return { busy, progress, load };
}

function ProgressBar({ p }: { p: DemoProgress | null }) {
  const { t } = useApp();
  const pct = Math.round((p?.progress ?? 0) * 100);
  return (
    <div className="demo-prog" role="status" aria-live="polite">
      <div className="pbar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct} aria-label={t("Setting up the demo…")}><span style={{ width: `${Math.max(pct, 4)}%` }} /></div>
      <span className="small muted">{p?.stage ? t(p.stage) : t("Starting…")} · {pct}%</span>
    </div>
  );
}

export function DemoChoice() {
  const { t } = useApp();
  const { busy, progress, load } = useDemoLoader();
  return (
    <>
      <button id="demo-recorded" className="start-card feature" disabled={!!busy} onClick={() => load("recorded")}>
        <span className="ptile accent"><Icon name="sparkles" size={22} /></span>
        <b>{busy === "recorded" ? t("Opening the sample project…") : t("Explore the sample project")}</b>
        <span className="small">{t("A data-centre project with real-looking bids, suppliers, equipment and route alerts. Opens instantly.")}</span>
        <span className="go">{t("Open sample")}<Icon name="arrowRight" size={14} /></span></button>
      <button id="demo" className="start-card" disabled={!!busy} onClick={() => load("live")}>
        <span className="ptile teal"><Icon name="zap" size={22} /></span>
        <b>{busy === "live" ? t("Building the sample project…") : t("Build the sample from scratch")}</b>
        <span className="small">{t("Watch every assistant read the documents and work out the results step by step.")}</span>
        <span className="go">{t("Run it")}<Icon name="arrowRight" size={14} /></span></button>
      {busy === "live" && <ProgressBar p={progress} />}
    </>);
}

/** What the check found in an uploaded file: the flagged lines, each one openable on its page. */
function UploadResult({ res, show }: { res: DemoUpload; show: (s: DemoUpload["suspicious"][number]) => void }) {
  const { t } = useApp();
  return (
        <div className="up-res" role="status">
          <p><b>{res.filename}</b> · {res.pages ?? "?"} {t("pages")} · {res.flagged
            ? <span className="chip nodot bad"><Icon name="alert" size={12} />{res.flagged} {t(res.flagged === 1 ? "line flagged" : "lines flagged")}</span>
            : <span className="chip nodot ok"><Icon name="check" size={12} />{t("Nothing suspicious found")}</span>}</p>
          {res.suspicious.length > 0 && <ul className="rows">{res.suspicious.map((s, i) => (
            <li key={i}><span className="hc bad"><Icon name="eye" size={15} /></span>
              <div className="grow"><div className="rt"><q>{s.text}</q></div>
                <div className="rm">{t("page")} {s.page ?? "?"}{s.line != null && <>, {t("line")} {s.line}</>}{s.reason && <> · {s.reason}</>}</div></div>
              {s.page != null && /\.pdf$/i.test(res.filename) && <button type="button" className="ghost sm" onClick={() => show(s)}>{t("Show on the page")}</button>}
            </li>))}</ul>}
        </div>);
}

export function UploadOwn({ projectId }: { projectId: string }) {
  const { t, drawer } = useApp();
  const [kind, setKind] = useState<"bid" | "datasheet">("bid");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<DemoUpload | null>(null);
  const [name, setName] = useState("");
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault(); setErr(""); setRes(null);
    const file = (new FormData(e.currentTarget).get("file") as File | null);
    if (!file || !file.size) { setErr(t("Choose a file first.")); return; }
    if (file.size > UPLOAD_MAX_MB * MB) { setErr(t("This file is larger than 10 MB. Choose a smaller one.")); return; }
    const fd = new FormData(); fd.append("project_id", projectId); fd.append("kind", kind); fd.append("file", file);
    setBusy(true);
    try { setRes(await api<DemoUpload>("/demo/upload", { method: "POST", body: fd })); }
    catch (er) { setErr(errorText(er)); }
    finally { setBusy(false); }
  };
  const show = (s: DemoUpload["suspicious"][number]) => res && drawer(`${res.filename} · ${t("page")} ${s.page}`,
    <EvidenceView projectId={projectId} target={{ docId: res.document_id, filename: res.filename, page: s.page || 1, bbox: s.bbox ?? null, lineStart: s.line ?? null,
      tone: "bad", label: t("Flagged and ignored"), quote: s.text }} />);
  return (
    <section className="x-card up-card" id="upload-own" aria-labelledby="upload-own-h">
      <div className="up-info">
        <span className="up-ic" aria-hidden="true"><Icon name="shield" size={20} /></span>
        <h2 id="upload-own-h">{t("Check a supplier file before you trust it")}</h2>
        <p>{t("Upload a bid or a datasheet you received. QUVI reads every page and finds hidden text written to trick an AI, then ignores it.")}</p>
        <ol className="up-steps">
          <li><b>1</b>{t("Choose the file")}</li>
          <li><b>2</b>{t("Every page is scanned")}</li>
          <li><b>3</b>{t("See anything flagged on the page")}</li>
        </ol>
      </div>
      <form onSubmit={submit} className="up-form">
        <fieldset className="up-kind"><legend className="sr-only">{t("What is it?")}</legend>
          <label className={kind === "bid" ? "on" : ""}><input type="radio" name="kind" checked={kind === "bid"} onChange={() => setKind("bid")} />{t("A bid (PDF or XLSX)")}</label>
          <label className={kind === "datasheet" ? "on" : ""}><input type="radio" name="kind" checked={kind === "datasheet"} onChange={() => setKind("datasheet")} />{t("A datasheet (PDF)")}</label>
        </fieldset>
        <label className="up-drop"><Icon name="upload" size={22} /><span><b>{name || t("Choose a file")}</b><small>{t("PDF or XLSX, up to 10 MB")}</small></span>
          <input type="file" name="file" aria-label={t("File")} accept={kind === "bid" ? ".pdf,.xlsx" : ".pdf"} aria-describedby="upload-own-err"
            onChange={(e) => setName(e.currentTarget.files?.[0]?.name ?? "")} /></label>
        <div className="err" id="upload-own-err" role="alert">{err}</div>
        <button disabled={busy}>{busy ? t("Checking…") : t("Upload and check")}</button>
      </form>
      {res && <UploadResult res={res} show={show} />}
    </section>);
}
