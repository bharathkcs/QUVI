"use client";
/** Step 3: more ways to add bids. "Add revised bid" on a supplier's row (same supplier, next version) and "Bulk add bids":
 *  drop several PDF/XLSX files, QUVI suggests each supplier's name from the letterhead, you confirm, they upload as jobs. */
import { useState } from "react";
import { api } from "@/lib/api";
import { useApp } from "@/lib/app";
import { useJob } from "@/lib/jobs";
import { Icon } from "../icons";
import { JobBar } from "../job-bar";
import { Panel } from "../ui";

export type Call = (fn: () => Promise<unknown>, msg?: string) => Promise<void>;
const BID_FILES = ".pdf,.xlsx";

interface Suggestion { filename: string; vendor_name: string | null; source: { page: number; line: number } | null; error: string | null }
interface Pending { file: File; name: string; hint: string }

function useUploadBid(pkgId: string, opened: boolean) {
  const job = useJob();
  const upload = async (vendor: string, file: File) => {
    const f = new FormData(); f.append("vendor_name", vendor); f.append("file", file);
    await job.run(`/packages/${pkgId}/bids/upload`, { body: f });
  };
  const releve = async () => { if (opened) await job.run(`/packages/${pkgId}/leveling/run`).catch(() => undefined); };
  return { step: job.step, upload, releve };
}

/** A small upload button on a supplier's row: the file becomes that supplier's next bid version. */
export function RevisedBid({ pkgId, vendor, opened, call }: { pkgId: string; vendor: string; opened: boolean; call: Call }) {
  const { t } = useApp();
  const up = useUploadBid(pkgId, opened);
  const pick = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]; e.target.value = "";
    if (file) call(async () => { await up.upload(vendor, file); await up.releve(); }, "Revised bid added as a new version.");
  };
  return (
    <label className={`btn ghost sm icon-only ${up.step ? "busy" : ""}`} title={t("Add revised bid")} onClick={(e) => e.stopPropagation()}>
      <Icon name="upload" size={14} /><span className="sr-only">{t("Add revised bid")}: {vendor}</span>
      <input type="file" accept={BID_FILES} className="sr-only" disabled={!!up.step} onChange={pick} />
    </label>);
}

function hintFor(s: Suggestion, t: (k: string) => string): string {
  if (s.error) return s.error;
  if (s.vendor_name && s.source) return `${t("Read from page")} ${s.source.page}, ${t("line")} ${s.source.line}`;
  return t("No name found in the file: type it");
}

function PendingList({ rows, setRows }: { rows: Pending[]; setRows: (r: Pending[]) => void }) {
  const { t } = useApp();
  return (
    <table className="x-table bulk-bids">
      <thead><tr><th>{t("File")}</th><th>{t("Supplier name")}</th><th>{t("Where the name came from")}</th></tr></thead>
      <tbody>{rows.map((r, i) => (
        <tr key={r.file.name + i}><td>{r.file.name}</td>
          <td><input aria-label={`${t("Supplier name")}: ${r.file.name}`} value={r.name} maxLength={120} required
            onChange={(e) => setRows(rows.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} /></td>
          <td className="small muted">{r.hint}</td></tr>))}</tbody>
    </table>);
}

export function BulkBids({ pkgId, opened, call }: { pkgId: string; opened: boolean; call: Call }) {
  const { t, toast } = useApp();
  const up = useUploadBid(pkgId, opened);
  const [rows, setRows] = useState<Pending[]>([]);
  const [reading, setReading] = useState(false);
  const choose = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files || []); e.target.value = "";
    if (!files.length) return;
    const fd = new FormData(); files.forEach((f) => fd.append("files", f));
    setReading(true);
    try {
      const sug = await api<Suggestion[]>(`/packages/${pkgId}/bids/suggest-name`, { method: "POST", body: fd });
      setRows(files.map((file, i) => ({ file, name: sug[i]?.vendor_name || "", hint: hintFor(sug[i], t) })));
    } catch { toast(t("Could not read the files. Try again."), "bad"); } finally { setReading(false); }
  };
  const ok = rows.length > 0 && rows.every((r) => r.name.trim());
  const addAll = () => call(async () => {
    for (const r of rows) await up.upload(r.name.trim(), r.file);
    await up.releve(); setRows([]);
  }, opened ? "Bids added. The comparison was updated." : "Bids added and sealed.");
  return (
    <Panel icon="layers" tone="info" title={t("Bulk add bids")} sub={t("Drop several PDF or Excel bids. QUVI suggests each supplier's name from the letterhead; check them, then add.")}>
      <div className="iv-form bulk">
        <label>{t("Bid files")}<input type="file" multiple accept={BID_FILES} onChange={choose} disabled={reading || !!up.step} /></label>
        {reading && <p className="small muted">{t("Reading the letterheads…")}</p>}
        {rows.length > 0 && <PendingList rows={rows} setRows={setRows} />}
        {rows.length > 0 && <div className="row u-gap-8"><button disabled={!ok || !!up.step} onClick={addAll}><Icon name="upload" size={14} />{t("Add")} {rows.length} {t("bids")}</button>
          <button type="button" className="ghost" onClick={() => setRows([])}>{t("Cancel")}</button></div>}
        <JobBar step={up.step} />
      </div>
    </Panel>);
}
