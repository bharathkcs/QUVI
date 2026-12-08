"use client";
/** Step 3: add or update equipment after the project exists: upload the schedule and/or procurement log (CSV), with
 *  downloadable templates. The files are read as a background job; matching items are created or updated. */
import { useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp } from "@/lib/app";
import { JobStep, runJob } from "@/lib/jobs";
import { Icon } from "../icons";
import { JobBar } from "../job-bar";
import { Panel } from "../ui";

interface Proposed { proposals: { items: { code: string }[] } }

export function TrackerUpload({ onDone }: { onDone: () => void }) {
  const { t, project, toast } = useApp();
  const [step, setStep] = useState<JobStep | null>(null);
  const pid = project?.id ?? "";
  const pick = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || []); e.target.value = "";
    if (!files.length) return;
    const fd = new FormData(); files.forEach((f) => fd.append("files", f));
    try {
      const res = (await runJob(`/projects/${pid}/files`, { body: fd }, setStep)) as unknown as Proposed;
      const codes = res.proposals.items.map((i) => i.code);
      await api(`/projects/${pid}/proposals/confirm`, { method: "POST", body: { package_codes: [], item_codes: codes } });
      toast(`${codes.length} ${t("items added or updated.")}`, codes.length ? "ok" : "info"); onDone();
    } catch (er) { toast(errorText(er), "bad"); } finally { setStep(null); }
  };
  return (
    <Panel icon="upload" tone="info" title={t("Upload schedule / procurement log")}
      sub={t("CSV files. New item codes are added; existing ones get the new dates and supplier details.")}>
      <div className="row u-gap-12 tracker-up">
        <label className="btn ghost sm"><Icon name="upload" size={14} />{t("Choose CSV files")}
          <input type="file" multiple accept=".csv" className="sr-only" disabled={!!step} onChange={pick} /></label>
        <a className="btn ghost sm" href="/templates/schedule.csv" download><Icon name="download" size={14} />{t("Schedule template")}</a>
        <a className="btn ghost sm" href="/templates/procurement_log.csv" download><Icon name="download" size={14} />{t("Procurement log template")}</a>
      </div>
      <p className="small muted">{t("Route example: Hamburg>Suez Canal>Chennai Port>Site. Dates as YYYY-MM-DD.")}</p>
      <JobBar step={step} />
    </Panel>);
}
