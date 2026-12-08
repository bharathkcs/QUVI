"use client";
/** Background jobs (TRACK03 Step 1): long work (open bids, compare, read uploads) answers 202 {job_id} at once;
 *  the page polls GET /jobs/{id} every 1.5 s and shows the step in plain words until the job is done. */
import { useCallback, useState } from "react";
import { api } from "./api";

export const JOB_POLL_MS = 1500;
const JOB_GIVE_UP_MS = 15 * 60 * 1000;

export type JobView = { job_id: string; kind: string; status: "queued" | "running" | "done" | "failed"; step: string | null;
  progress: number; result: Record<string, unknown> | null; error: string | null };

export type JobStep = { step: string; progress: number };

function withBackground(path: string): string {
  return path + (path.includes("?") ? "&" : "?") + "background=true";
}

function newKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`;
}

const pause = (ms: number) => new Promise((ok) => setTimeout(ok, ms));

/** Poll a job until it ends; resolves with its result, rejects with its plain-words error. */
export async function waitForJob(jobId: string, onStep?: (s: JobStep) => void): Promise<Record<string, unknown>> {
  const until = Date.now() + JOB_GIVE_UP_MS;
  while (Date.now() < until) {
    const j = await api<JobView>(`/jobs/${jobId}`);
    if (j.status === "done") return j.result || {};
    if (j.status === "failed") throw new Error(j.error || "This step failed. Please try again.");
    onStep?.({ step: j.step || "Working", progress: j.progress });
    await pause(JOB_POLL_MS);
  }
  throw new Error("This is taking longer than expected. It keeps running; check back in a few minutes.");
}

/** Start long work as a job (one Idempotency-Key per click, so a double-click is one job) and wait for it. */
export async function runJob(path: string, opts: { method?: string; body?: unknown } = {}, onStep?: (s: JobStep) => void): Promise<Record<string, unknown>> {
  const started = await api<{ job_id: string }>(withBackground(path), { method: opts.method || "POST", body: opts.body,
    headers: { "Idempotency-Key": newKey() } });
  onStep?.({ step: "Waiting to start", progress: 0 });
  return waitForJob(started.job_id, onStep);
}

/** One running job per component: `run` starts it and resolves when it ends; `step` is what to show meanwhile. */
export function useJob(): { step: JobStep | null; run: (path: string, opts?: { method?: string; body?: unknown }) => Promise<Record<string, unknown>> } {
  const [step, setStep] = useState<JobStep | null>(null);
  const run = useCallback(async (path: string, opts: { method?: string; body?: unknown } = {}) => {
    try { return await runJob(path, opts, setStep); } finally { setStep(null); }
  }, []);
  return { step, run };
}
