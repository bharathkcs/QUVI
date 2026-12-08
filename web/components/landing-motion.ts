"use client";
/** Shared motion helpers for the public landing page. Everything here respects reduced motion (OS setting or
 *  Settings > Appearance): auto-play stops and scenes simply show their final frame. */
import { useEffect, useRef, useState } from "react";

/** True when the person asked for less motion, in the OS or in Settings > Appearance. */
export const calm = () =>
  typeof window !== "undefined" &&
  (matchMedia("(prefers-reduced-motion: reduce)").matches || document.documentElement.dataset.motion === "reduced");

/** Steps through `count` scenes every `ms` while the block is on screen and not hovered or focused.
 *  `running` is false while paused, so progress bars can stop with it. */
export function useAutoCycle<T extends HTMLElement>(count: number, ms: number) {
  const ref = useRef<T>(null);
  const [on, setOn] = useState(0);
  const [hold, setHold] = useState(false);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el || typeof IntersectionObserver === "undefined") { setVisible(true); return; }
    const io = new IntersectionObserver((es) => setVisible(es.some((e) => e.isIntersecting)), { threshold: 0.25 });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  const running = visible && !hold;
  useEffect(() => {
    if (!running || calm()) return;
    const id = setTimeout(() => setOn((i) => (i + 1) % count), ms);
    return () => clearTimeout(id);
  }, [running, on, count, ms]);

  const holdProps = {
    onPointerEnter: () => setHold(true), onPointerLeave: () => setHold(false),
    onFocus: () => setHold(true), onBlur: () => setHold(false),
  };
  return { ref, on, setOn, running, holdProps };
}
