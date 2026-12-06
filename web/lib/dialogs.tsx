"use client";
import { ReactNode, useEffect, useRef, useState } from "react";
import type { DialogState } from "./overlays";

/** Side panel over a dimmed page. Escape, the close button or a click on the dimmed page closes it; focus returns where it was. */
export function Drawer({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const close = useRef(onClose);
  useEffect(() => { close.current = onClose; });
  const [back] = useState(() => (typeof document === "undefined" ? null : (document.activeElement as HTMLElement | null)));
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape" && !e.defaultPrevented && !document.querySelector(".dialog, .palette")) close.current(); };
    document.addEventListener("keydown", esc);
    document.body.style.overflow = "hidden";
    return () => { document.removeEventListener("keydown", esc); document.body.style.overflow = ""; back?.focus?.(); };
  }, [back]);
  return (
    <>
      <div className="scrim" onClick={onClose} aria-hidden="true" />
      <div className="drawer" role="dialog" aria-modal="true" aria-labelledby="drawer-title" id="drawer">
        <div className="drawer-head"><h2 id="drawer-title">{title}</h2>
          <button className="icon" id="drawer-close" aria-label="Close" autoFocus onClick={onClose}>
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12" /></svg>
          </button></div>
        <div id="drawer-body">{children}</div>
      </div>
    </>
  );
}

/** A centred modal for confirm and prompt. Enter confirms, Escape cancels; a prompt enforces its minimum length. */
export function Dialog({ d, t, onDone }: { d: NonNullable<DialogState>; t: (k: string) => string; onDone: (v: string | null) => void }) {
  const [v, setV] = useState("");
  const done = useRef(onDone);
  useEffect(() => { done.current = onDone; });
  const [back] = useState(() => (typeof document === "undefined" ? null : (document.activeElement as HTMLElement | null)));
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { e.preventDefault(); done.current(null); } };
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("keydown", esc); back?.focus?.(); };
  }, [back]);
  const short = d.kind === "prompt" && v.trim().length < (d.minLength || 1);
  return (
    <>
      <div className="scrim scrim-top" onClick={() => onDone(null)} aria-hidden="true" />
      <form className="dialog" role="alertdialog" aria-modal="true" aria-labelledby="dlg-t" onSubmit={(e) => { e.preventDefault(); if (!short) onDone(d.kind === "prompt" ? v.trim() : "ok"); }}>
        <div className={`dialog-icon ${d.danger ? "bad" : ""}`} aria-hidden="true">{d.danger ? "!" : "?"}</div>
        <h2 id="dlg-t">{d.title}</h2>
        {d.body && <div className="muted">{d.body}</div>}
        {d.kind === "prompt" && <label className="u-mt-14">{d.label}
          <textarea rows={3} autoFocus value={v} placeholder={d.placeholder} onChange={(e) => setV(e.target.value)} />
          {d.minLength ? <span className="small muted u-fw-500">{v.trim().length}/{d.minLength} {t("characters minimum")}</span> : null}</label>}
        <div className="row u-jc-end u-mt-18">
          <button type="button" className="ghost" onClick={() => onDone(null)} autoFocus={d.kind === "confirm"}>{t("Cancel")}</button>
          <button className={d.danger ? "danger" : ""} disabled={short}>{d.confirmLabel || t("Confirm")}</button></div>
      </form>
    </>
  );
}
