"use client";
/** The side panel's width: drag its left edge (or focus the edge and use the arrow keys). The width is remembered in this
 *  browser and published as --as-w, so the page beside the panel makes room for it. */
import { KeyboardEvent, PointerEvent, ReactNode, useCallback, useEffect, useState } from "react";
import { store } from "@/lib/api";
import { useApp } from "@/lib/app";

const KEY = "pd_as_w";
const MIN_W = 380;
const MAX_W = 760;
const DEFAULT_W = 460;
const STEP = 24;

const clamp = (w: number): number => Math.round(Math.min(Math.max(w, MIN_W), Math.min(MAX_W, window.innerWidth - 40)));

export function useSideWidth(enabled: boolean): { width: number; handle: ReactNode } {
  const { t } = useApp();
  const [width, setWidth] = useState<number>(() => {
    const saved = typeof window === "undefined" ? NaN : Number(store.get(KEY));
    return Number.isFinite(saved) && saved > 0 ? saved : DEFAULT_W;
  });
  useEffect(() => {
    if (!enabled) return;
    document.documentElement.style.setProperty("--as-w", `${width}px`);
  }, [width, enabled]);
  const set = useCallback((w: number) => { const c = clamp(w); setWidth(c); store.set(KEY, String(c)); }, []);
  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    const move = (ev: globalThis.PointerEvent) => set(window.innerWidth - ev.clientX);
    const up = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); document.body.classList.remove("as-resizing"); };
    document.body.classList.add("as-resizing");
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
  };
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "ArrowLeft") { e.preventDefault(); set(width + STEP); }
    if (e.key === "ArrowRight") { e.preventDefault(); set(width - STEP); }
  };
  const handle = (
    <div className="as-resize" role="separator" aria-orientation="vertical" aria-label={t("Resize the assistant panel")} tabIndex={0}
      aria-valuemin={MIN_W} aria-valuemax={MAX_W} aria-valuenow={width} onPointerDown={onPointerDown} onKeyDown={onKey}
      onDoubleClick={() => set(DEFAULT_W)} title={t("Drag to resize. Double-click to reset.")} />);
  return { width, handle };
}
