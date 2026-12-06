/** Appearance preferences that live in this browser only: accent colour, density and motion.
 *  Light/dark stays on the server profile (`/me.theme`) so it follows the person between devices. */
import { store } from "./api";

export type Accent = "quvi" | "orange";
export type Density = "comfortable" | "compact";
export type Motion = "full" | "reduced";

export interface Appearance { accent: Accent; density: Density; motion: Motion }

export const ACCENTS: { key: Accent; label: string; swatch: string }[] = [
  { key: "quvi", label: "QUVI green buttons (default)", swatch: "#237a43" },
  { key: "orange", label: "Orange buttons", swatch: "#c2410c" },
];

const DEFAULTS: Appearance = { accent: "quvi", density: "comfortable", motion: "full" };
const KEY = "pd_appearance_v2";

export function readAppearance(): Appearance {
  try {
    const raw = JSON.parse(store.get(KEY) || "{}") as Partial<Appearance>;
    return {
      accent: ACCENTS.some((a) => a.key === raw.accent) ? (raw.accent as Accent) : DEFAULTS.accent,
      density: raw.density === "compact" ? "compact" : "comfortable",
      motion: raw.motion === "reduced" ? "reduced" : "full",
    };
  } catch { return DEFAULTS; }
}

export function applyAppearance(a: Appearance): void {
  const d = document.documentElement.dataset;
  d.accent = a.accent; d.density = a.density; d.motion = a.motion;
}

export function saveAppearance(a: Appearance): void {
  store.set(KEY, JSON.stringify(a));
  applyAppearance(a);
}

/** Runs before first paint (inlined in <head>) so the page never flashes the wrong accent or density. */
export const BOOT_SCRIPT = `try{var a=JSON.parse(localStorage.getItem("${KEY}")||"{}"),d=document.documentElement.dataset;d.accent=["quvi","orange"].indexOf(a.accent)>=0?a.accent:"quvi";d.density=a.density||"comfortable";d.motion=a.motion||"full";if(matchMedia("(prefers-color-scheme: dark)").matches)d.theme="dark"}catch(e){}`;

/** Storage key of the AI mode a demo project was loaded in. */
export const modeKey = (projectId: string) => `pd_mode_${projectId}`;
