"use client";
/** A file list that grows: drop files on it or choose them in as many goes as you like (file 1 now, file 10 later; the
 *  system dialog's Shift-click range is not needed). Each file shows its kind and size and can be removed. The same file
 *  (name + size) is never added twice. */
import { DragEvent, useRef, useState } from "react";
import { useApp } from "@/lib/app";
import { Icon } from "./icons";

const KB = 1024;
const MB = KB * KB;

export const fileKey = (f: File) => `${f.name}:${f.size}`;

const sizeText = (n: number) => (n >= MB ? `${(n / MB).toFixed(1)} MB` : `${Math.max(1, Math.round(n / KB))} KB`);

function kindOf(name: string): string {
  const ext = name.toLowerCase().split(".").pop() || "";
  return ext === "csv" ? "Schedule or log (CSV)" : ext === "pdf" ? "Specification (PDF)" : ext.toUpperCase();
}

/** Adds the new files to the list, skipping any already there and any whose extension is not accepted. */
export function mergeFiles(cur: File[], add: File[], accept: string[]): File[] {
  const have = new Set(cur.map(fileKey));
  const ok = add.filter((f) => accept.some((a) => f.name.toLowerCase().endsWith(a)) && !have.has(fileKey(f)));
  return [...cur, ...ok];
}

interface FilePickerProps { files: File[]; onChange: (files: File[]) => void; accept: string[]; label: string; hint: string; disabled?: boolean }

export function FilePicker({ files, onChange, accept, label, hint, disabled = false }: FilePickerProps) {
  const { t } = useApp();
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const add = (list: FileList | null) => { if (list?.length) onChange(mergeFiles(files, Array.from(list), accept)); };
  const drop = (e: DragEvent<HTMLDivElement>) => { e.preventDefault(); setOver(false); if (!disabled) add(e.dataTransfer.files); };
  return (
    <div className="fp">
      <div className={`fp-drop ${over ? "over" : ""}`} onDragOver={(e) => { e.preventDefault(); setOver(true); }} onDragLeave={() => setOver(false)} onDrop={drop}>
        <span className="fp-ic" aria-hidden="true"><Icon name="upload" size={18} /></span>
        <div className="u-min0 grow"><b>{t("Drop files here, or add them one by one")}</b><span className="small muted">{t(hint)}</span></div>
        <button type="button" className="ghost" disabled={disabled} onClick={() => input.current?.click()}><Icon name="plus" size={14} />{t("Add files")}</button>
        <input ref={input} type="file" multiple hidden accept={accept.join(",")} aria-label={label}
          onChange={(e) => { add(e.target.files); e.target.value = ""; }} />
      </div>
      {files.length > 0 && <ul className="fp-list" aria-label={t("Files to upload")}>{files.map((f) => (
        <li key={fileKey(f)}><Icon name="file" size={15} /><span className="u-min0 grow"><b>{f.name}</b><span className="small muted">{t(kindOf(f.name))} · {sizeText(f.size)}</span></span>
          <button type="button" className="ghost sm icon-only" disabled={disabled} aria-label={`${t("Remove")} ${f.name}`}
            onClick={() => onChange(files.filter((x) => fileKey(x) !== fileKey(f)))}><Icon name="close" size={14} /></button></li>))}</ul>}
    </div>);
}
