"use client";
/** J-05: a six-step guided tour for a first-time reviewer: answer -> proof -> hidden-text catch -> global event ->
 *  critical path -> Ask. No library. It never opens by itself (so it cannot block normal work); the "Tour" button in
 *  the top bar starts it. Skippable at every step; Escape closes it, the arrow keys move between steps, focus stays
 *  inside while it is open and returns to the button afterwards. The current step survives page changes. */
import { useCallback } from "react";
import { useApp } from "@/lib/app";
import { useStoredString } from "@/lib/hooks";
import { Icon, IconName } from "./icons";

interface TourStep { key: string; icon: IconName; title: string; body: string; href?: string; ask?: boolean }

export const TOUR_STEPS: TourStep[] = [
  { key: "answer", icon: "target", href: "/", title: "1. The answer first",
    body: "Home opens with one sentence per package: can it be awarded today, to whom, for how much, and what is still open." },
  { key: "proof", icon: "checkCircle", href: "/proof/", title: "2. The proof",
    body: "How the results are tested: first-run and current scores on sealed blind sets, cost per run, and where the baseline still wins." },
  { key: "hidden", icon: "eye", href: "/packages/", title: "3. The hidden-text catch",
    body: "Open a package and its Files tab. Text hidden in a bid that tries to instruct the AI is flagged and ignored." },
  { key: "event", icon: "globe", href: "/alerts/", title: "4. A global event",
    body: "A disruption on a delivery route is matched to the items that travel through it, with a severity and the items affected." },
  { key: "path", icon: "route", href: "/items/", title: "5. The critical path",
    body: "For each item: the chance it arrives late, the latest safe order date, and which delay would push the project." },
  { key: "ask", icon: "sparkles", ask: true, title: "6. Ask",
    body: "Ask a question in plain words. Every answer cites the page it came from, and it says so when it does not know." },
];

const KEY = "pd_tour_step";

/** Tour state shared by the button and the overlay. A stored step means the tour is open. */
export function useTour() {
  const [raw, setRaw] = useStoredString(KEY);
  const n = Number(raw);
  const step = raw && Number.isInteger(n) && n >= 0 && n < TOUR_STEPS.length ? n : null;
  const go = useCallback((to: number | null) => setRaw(to == null ? "" : String(to)), [setRaw]);
  return { step, start: () => go(0), go, close: () => go(null) };
}

export function TourButton({ onStart }: { onStart: () => void }) {
  const { t } = useApp();
  return (
    <button type="button" className="ghost sm tour-btn" id="tour-start" onClick={onStart} title={t("A six-step guided tour")}>
      <Icon name="flag" size={14} /><span className="tour-label">{t("Tour")}</span>
    </button>
  );
}
