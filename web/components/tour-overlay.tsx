"use client";
import { useRouter } from "next/navigation";
import { useEffect, useRef } from "react";
import { useApp } from "@/lib/app";
import { useAssistant } from "./assistant";
import { Icon } from "./icons";
import { TOUR_STEPS } from "./tour";

/** Keep Tab inside the dialog: from the last control it wraps to the first, and back. */
function trapTab(e: React.KeyboardEvent, box: HTMLElement) {
  const f = Array.from(box.querySelectorAll<HTMLElement>("button, a[href]"));
  if (!f.length) return;
  const first = f[0], end = f[f.length - 1];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); end.focus(); }
  else if (!e.shiftKey && document.activeElement === end) { e.preventDefault(); first.focus(); }
}

interface TourNav { step: number; go: (n: number) => void; close: () => void }

function TourDots({ step }: { step: number }) {
  const { t } = useApp();
  return (
    <ol className="tour-dots" aria-label={t("Tour steps")}>
      {TOUR_STEPS.map((x, i) => (
        <li key={x.key} className={i === step ? "now" : i < step ? "on" : ""} aria-current={i === step ? "step" : undefined}>
          <span className="sr-only">{t(x.title)}</span></li>))}
    </ol>
  );
}

function TourActions({ step, go, close }: TourNav) {
  const { t } = useApp();
  const router = useRouter();
  const assistant = useAssistant();
  const s = TOUR_STEPS[step];
  const last = step === TOUR_STEPS.length - 1;
  const show = () => { if (s.ask) assistant.show(); else if (s.href) router.push(s.href); };
  return (
    <div className="tour-actions">
      <button type="button" className="subtle sm" onClick={close}>{t("Skip tour")}</button>
      <span className="grow" />
      <button type="button" className="ghost sm" onClick={show}>{t(s.ask ? "Open the assistant" : "Show me")}</button>
      <button type="button" className="ghost sm" onClick={() => go(step - 1)} disabled={step === 0}>{t("Back")}</button>
      <button type="button" className="sm" data-autofocus onClick={() => (last ? close() : go(step + 1))}>
        {t(last ? "Finish" : "Next")}{!last && <Icon name="arrowRight" size={13} />}</button>
    </div>
  );
}

export function TourOverlay({ step, go, close }: TourNav) {
  const { t } = useApp();
  const box = useRef<HTMLDivElement>(null);
  const s = TOUR_STEPS[step];
  const last = step === TOUR_STEPS.length - 1;

  useEffect(() => { box.current?.querySelector<HTMLElement>("[data-autofocus]")?.focus(); }, [step]);
  useEffect(() => () => document.getElementById("tour-start")?.focus(), []);

  const onKey = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") { e.preventDefault(); close(); }
    else if (e.key === "ArrowRight" && !last) { e.preventDefault(); go(step + 1); }
    else if (e.key === "ArrowLeft" && step > 0) { e.preventDefault(); go(step - 1); }
    else if (e.key === "Tab" && box.current) trapTab(e, box.current);
  };
  return (
    <>
      <div className="scrim tour-scrim" aria-hidden="true" onClick={close} />
      <div className="tour" role="dialog" aria-modal="true" aria-labelledby="tour-title" aria-describedby="tour-body" ref={box} onKeyDown={onKey} id="tour">
        <div className="tour-head">
          <span className="ptile accent"><Icon name={s.icon} size={16} /></span>
          <span className="tour-count">{t("Step")} {step + 1} / {TOUR_STEPS.length}</span>
          <button type="button" className="icon" onClick={close} aria-label={t("Skip tour")}><Icon name="close" size={16} /></button>
        </div>
        <h2 id="tour-title">{t(s.title)}</h2>
        <p id="tour-body">{t(s.body)}</p>
        <TourDots step={step} />
        <TourActions step={step} go={go} close={close} />
      </div>
    </>
  );
}
