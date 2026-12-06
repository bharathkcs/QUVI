/** True when the person asked for less motion (the app's own setting or the operating system's). The assistant then
 *  skips the "thinking" pause and shows answers at once. CSS animations are switched off by the one global rule in
 *  utilities.css; this covers the timers that only JavaScript knows about. */
export function reducedMotion(): boolean {
  if (typeof window === "undefined") return true;
  return document.documentElement.dataset.motion === "reduced" || window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}
