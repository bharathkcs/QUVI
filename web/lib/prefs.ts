/** Appearance preferences that live in this browser only: colour theme, density and motion.
 *  Light/dark stays on the server profile (`/me.theme`) so it follows the person between devices.
 *  The colour theme defaults to "site": the theme the admin picked in the console, the same for everyone. */
import { store } from "./api";
import { colorsFor, DEFAULT_COLORS, PALETTE_CSS_KEY, PALETTES, PaletteColors, PaletteKey, validColors } from "./palettes";

export type PaletteChoice = "site" | PaletteKey;
export type Density = "comfortable" | "compact";
export type Motion = "full" | "reduced";

export interface Appearance { palette: PaletteChoice; custom: PaletteColors; density: Density; motion: Motion }

export const DEFAULT_APPEARANCE: Appearance = { palette: "site", custom: DEFAULT_COLORS, density: "comfortable", motion: "full" };
const KEY = "pd_appearance_v2";
const CHOICES: string[] = ["site", ...PALETTES.map((p) => p.key), "custom"];

export function readAppearance(): Appearance {
  try {
    const raw = JSON.parse(store.get(KEY) || "{}") as Partial<Appearance> & { accent?: string };
    const legacy = raw.accent === "orange" ? "orange" : undefined;           // the old two-colour setting
    const palette = raw.palette ?? legacy;
    return {
      palette: palette && CHOICES.includes(palette) ? (palette as PaletteChoice) : DEFAULT_APPEARANCE.palette,
      custom: validColors(raw.custom) ? raw.custom : DEFAULT_COLORS,
      density: raw.density === "compact" ? "compact" : "comfortable",
      motion: raw.motion === "reduced" ? "reduced" : "full",
    };
  } catch { return DEFAULT_APPEARANCE; }
}

export function applyAppearance(a: Appearance): void {
  const d = document.documentElement.dataset;
  d.density = a.density; d.motion = a.motion;
}

export function saveAppearance(a: Appearance): void {
  store.set(KEY, JSON.stringify(a));
  applyAppearance(a);
}

/** True when the admin made the site colours compulsory (console > Colours). */
export const paletteLocked = (rc: Record<string, unknown>): boolean => rc["ui.lock_palette"] === true;

/** The colours this person sees: their own choice, unless they follow the site theme or the admin locked it. */
export function effectiveColors(rc: Record<string, unknown>, a: Appearance): PaletteColors | null {
  if (paletteLocked(rc) || a.palette === "site") return colorsFor(String(rc["ui.palette"] ?? "quvi"), rc["ui.custom_colors"]);
  return colorsFor(a.palette, a.custom);
}

/** Runs before first paint (inlined in <head>): light theme (the default; /bootstrap may switch to dark), density, motion, and the last palette stylesheet this browser used,
 *  so the page never flashes the wrong colours while /bootstrap loads. */
export const BOOT_SCRIPT = `try{var a=JSON.parse(localStorage.getItem("${KEY}")||"{}"),d=document.documentElement.dataset;d.density=a.density||"comfortable";d.motion=a.motion||"full";d.theme="light";var c=localStorage.getItem("${PALETTE_CSS_KEY}");if(c){var s=document.createElement("style");s.id="quvi-palette";s.textContent=c;document.head.appendChild(s)}}catch(e){}`;

/** Storage key of the AI mode a demo project was loaded in. */
export const modeKey = (projectId: string) => `pd_mode_${projectId}`;
