import { useEffect, useState } from "react";

export interface ProofNumber { label: string; value: string }
interface RawMetric { metric?: string; set?: string; label?: string; now?: number | null }
const PICK: Record<string, string> = {
  "B-LEVEL/wrong_winners": "Wrong winners on sealed bid sets",
  "B-SUBM/false_approved": "Datasheets wrongly approved",
};

/** A few headline numbers from /proof.json; any failure just means the strip is not shown. */
export function useProofNumbers(): ProofNumber[] {
  const [nums, setNums] = useState<ProofNumber[]>([]);
  useEffect(() => {
    let live = true;
    fetch("/proof.json").then((r) => (r.ok ? r.json() : Promise.reject(new Error("no proof")))).then((p: { metrics?: RawMetric[] }) => {
      const out = (p.metrics ?? []).filter((m) => m.now != null && PICK[`${m.set}/${m.metric}`])
        .map((m) => ({ label: PICK[`${m.set}/${m.metric}`], value: String(m.now) }));
      if (live) setNums(out);
    }).catch(() => { /* proof numbers are optional */ });
    return () => { live = false; };
  }, []);
  return nums;
}
