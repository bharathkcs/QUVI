"use client";
import { ReactNode } from "react";

export type ToastTone = "ok" | "bad" | "info";
export interface ConfirmOpts { title: string; body?: ReactNode; confirmLabel?: string; danger?: boolean }
export interface PromptOpts extends ConfirmOpts { label: string; minLength?: number; placeholder?: string }
export interface Toast { id: number; text: string; tone: ToastTone }
export type DialogState = (PromptOpts & { kind: "confirm" | "prompt"; resolve: (v: string | null) => void }) | null;

/** Stacked, dismissible notifications (polite live region). */
export function Toasts({ toasts, onDismiss }: { toasts: Toast[]; onDismiss: (id: number) => void }) {
  return (
    <div className="toasts" role="status" aria-live="polite">{toasts.map((x) => (
      <div key={x.id} className={`toast ${x.tone}`}><span className="ti" aria-hidden="true">{x.tone === "bad" ? "!" : x.tone === "info" ? "i" : "✓"}</span>
        <span>{x.text}</span><button className="tx" aria-label="Dismiss" onClick={() => onDismiss(x.id)}>×</button></div>))}</div>
  );
}
