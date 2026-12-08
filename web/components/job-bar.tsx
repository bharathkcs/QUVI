"use client";
/** What a background job is doing right now ("Comparing bids…") with a thin progress bar. Shown while useJob runs. */
import { useApp } from "@/lib/app";
import type { JobStep } from "@/lib/jobs";

const PCT = 100;

export function JobBar({ step }: { step: JobStep | null }) {
  const { t } = useApp();
  if (!step) return null;
  const pct = Math.round(Math.max(0.04, step.progress) * PCT);
  return (
    <div className="job-bar" role="status" aria-live="polite">
      <span className="job-step">{t(step.step)}…</span>
      <span className="job-track" aria-hidden="true"><i style={{ width: `${pct}%` }} /></span>
    </div>);
}
