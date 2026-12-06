/** Colour themes. A theme is three colours (buttons, highlights, brand band); every other brand token, in light and dark,
 *  is derived from them with readable text guaranteed (WCAG AA 4.5:1). Status colours (fine / attention / critical) and
 *  the section hues never change, so meaning stays the same in every theme. The palette names must match
 *  backend/app/runtime_config.py PALETTES (test_site_palette checks this). */
export interface PaletteColors { action: string; primary: string; shell: string }
export type PaletteKey = "quvi" | "ocean" | "royal" | "sunset" | "berry" | "forest" | "teal" | "ruby" | "gold" | "slate" | "orange" | "custom";

export const PALETTES: { key: Exclude<PaletteKey, "custom">; label: string; colors: PaletteColors }[] = [
  { key: "quvi", label: "QUVI (green and indigo)", colors: { action: "#237a43", primary: "#4f46e5", shell: "#1e1b4b" } },
  { key: "ocean", label: "Ocean (blue and teal)", colors: { action: "#0369a1", primary: "#0d9488", shell: "#0c4a6e" } },
  { key: "royal", label: "Royal (indigo and violet)", colors: { action: "#4f46e5", primary: "#7c3aed", shell: "#1e1b4b" } },
  { key: "sunset", label: "Sunset (orange and pink)", colors: { action: "#c2410c", primary: "#db2777", shell: "#431407" } },
  { key: "berry", label: "Berry (magenta and violet)", colors: { action: "#be185d", primary: "#7c3aed", shell: "#500724" } },
  { key: "forest", label: "Forest (deep green and teal)", colors: { action: "#15803d", primary: "#0f766e", shell: "#052e16" } },
  { key: "teal", label: "Teal (teal and sky)", colors: { action: "#0f766e", primary: "#0284c7", shell: "#134e4a" } },
  { key: "ruby", label: "Ruby (red and indigo)", colors: { action: "#b91c1c", primary: "#4338ca", shell: "#450a0a" } },
  { key: "gold", label: "Gold (amber and blue)", colors: { action: "#b45309", primary: "#1d4ed8", shell: "#451a03" } },
  { key: "slate", label: "Slate (graphite and blue)", colors: { action: "#334155", primary: "#2563eb", shell: "#0f172a" } },
  { key: "orange", label: "Orange buttons", colors: { action: "#c2410c", primary: "#4f46e5", shell: "#1e1b4b" } },
];
export const DEFAULT_COLORS: PaletteColors = PALETTES[0].colors;
export const PALETTE_PARTS: { key: keyof PaletteColors; label: string; hint: string }[] = [
  { key: "action", label: "Buttons", hint: "Main buttons and the logo" },
  { key: "primary", label: "Highlights", hint: "Selected menu item, tabs, links and focus" },
  { key: "shell", label: "Brand band", hint: "Dark band in the menu header and footer" },
];

export const isHex = (s: unknown): s is string => typeof s === "string" && /^#[0-9a-f]{6}$/i.test(s);
export const validColors = (c: unknown): c is PaletteColors =>
  !!c && typeof c === "object" && PALETTE_PARTS.every((p) => isHex((c as Record<string, unknown>)[p.key]));

/** The colours a theme key stands for; null for the built-in QUVI look, which needs no overrides. */
export function colorsFor(key: string | undefined, custom: unknown): PaletteColors | null {
  if (key === "custom") return validColors(custom) ? custom : null;
  if (!key || key === "quvi") return null;
  return PALETTES.find((p) => p.key === key)?.colors ?? null;
}

// ---- colour maths (sRGB) ----
type Rgb = [number, number, number];
const rgb = (h: string): Rgb => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16)) as Rgb;
const hex = (c: Rgb) => `#${c.map((v) => Math.round(Math.min(255, Math.max(0, v))).toString(16).padStart(2, "0")).join("")}`;
/** `amount` of colour b mixed into a (0 = a, 1 = b). */
export const mix = (a: string, b: string, amount: number) => { const x = rgb(a), y = rgb(b); return hex([0, 1, 2].map((i) => x[i] + (y[i] - x[i]) * amount) as Rgb); };
const lum = (h: string) => { const [r, g, b] = rgb(h).map((v) => { const s = v / 255; return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4; }); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
export const contrast = (a: string, b: string) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
/** Move `fg` towards `to` until it reads on `bg` at `ratio` (AA text = 4.5). */
function readable(fg: string, bg: string, to: string, ratio = 4.5): string {
  for (let t = 0; t <= 1; t += 0.05) { const c = mix(fg, to, t); if (contrast(c, bg) >= ratio) return c; }
  return to;
}
/** White or near-black, whichever reads better on `bg`. */
const inkOn = (bg: string, dark = "#0b0f19") => (contrast("#ffffff", bg) >= contrast(dark, bg) ? "#ffffff" : dark);
const rgba = (h: string, a: number) => `rgba(${rgb(h).join(", ")}, ${a})`;

const LIGHT_PANEL = "#ffffff", DARK_PANEL = "#151826", DARK_BG = "#0d0f17";

/** Light-theme tokens. Button fills are darkened until white text reads on them. */
export function lightTokens(c: PaletteColors): Record<string, string> {
  const action = contrast("#ffffff", c.action) >= 4.5 ? c.action : readable(c.action, "#ffffff", "#000000");
  const primary = readable(c.primary, LIGHT_PANEL, "#000000", 3);           // non-text UI (borders, focus) needs 3:1
  const soft = mix(c.primary, "#ffffff", 0.92);
  const shell = contrast(c.shell, "#ffffff") >= 7 ? c.shell : readable(c.shell, "#ffffff", "#000000", 7);
  return {
    "--brand": action, "--action": action, "--action-hover": mix(action, "#000000", 0.18), "--action-ink": inkOn(action),
    "--primary": primary, "--primary-hover": mix(primary, "#000000", 0.15), "--primary-ink": inkOn(primary),
    "--primary-soft": soft, "--primary-text": readable(primary, soft, "#000000"),
    "--hl": rgba(primary, 0.16), "--bg": mix(c.primary, "#f5f6fa", 0.96), "--panel-3": mix(c.primary, "#f1f3f8", 0.95),
    "--shell": shell, "--shell-2": mix(shell, "#ffffff", 0.14), "--shell-ink": mix(c.primary, "#ffffff", 0.93),
    "--shell-muted": readable(mix(c.primary, "#ffffff", 0.7), shell, "#ffffff"),
    "--grad-brand": `linear-gradient(135deg, ${primary} 0%, ${mix(primary, shell, 0.35)} 100%)`,
    "--grad-vivid": `linear-gradient(90deg, ${primary} 0%, ${mix(primary, action, 0.5)} 40%, ${action} 75%, #f59e0b 100%)`,
    "--grad-soft": `linear-gradient(135deg, ${soft} 0%, #ffffff 70%)`,
    "--shadow-hover": `0 8px 20px -8px ${rgba(shell, 0.22)}`,
  };
}

/** Dark-theme tokens: lighter fills that read on the dark panels, with dark text on them where that reads better. */
export function darkTokens(c: PaletteColors): Record<string, string> {
  const action = readable(c.action, DARK_PANEL, "#ffffff", 4.5);
  const primary = readable(c.primary, DARK_PANEL, "#ffffff", 4.5);
  const soft = mix(c.primary, DARK_PANEL, 0.78);
  return {
    "--brand": action, "--action": action, "--action-hover": mix(action, "#ffffff", 0.18), "--action-ink": inkOn(action, DARK_BG),
    "--primary": primary, "--primary-hover": mix(primary, "#ffffff", 0.2), "--primary-ink": inkOn(primary, DARK_BG),
    "--primary-soft": soft, "--primary-text": readable(primary, soft, "#ffffff"), "--hl": rgba(primary, 0.22),
    "--shell": mix(c.shell, "#000000", 0.55), "--shell-2": mix(c.shell, "#000000", 0.25),
    "--grad-brand": `linear-gradient(135deg, ${mix(primary, "#000000", 0.3)} 0%, ${mix(c.shell, "#000000", 0.2)} 100%)`,
    "--grad-vivid": `linear-gradient(90deg, ${primary} 0%, ${mix(primary, action, 0.5)} 40%, ${action} 75%, #fbbf24 100%)`,
    "--grad-soft": `linear-gradient(135deg, ${soft} 0%, ${DARK_PANEL} 70%)`,
  };
}

const block = (sel: string, t: Record<string, string>) => `${sel}{${Object.entries(t).map(([k, v]) => `${k}:${v}`).join(";")}}`;
/** A stylesheet that recolours the whole app; "" for the built-in look. Selectors outrank tokens.css (:root, [data-theme]). */
export function paletteCss(c: PaletteColors | null): string {
  if (!c || !validColors(c)) return "";
  return block("html:root", lightTokens(c)) + block('html[data-theme="dark"]', darkTokens(c));
}

export const PALETTE_CSS_KEY = "pd_palette_css";
const STYLE_ID = "quvi-palette";

/** Swap the live palette stylesheet and remember it, so the next visit paints in the right colours before any request. */
export function applyPalette(c: PaletteColors | null): void {
  const css = paletteCss(c);
  let el = document.getElementById(STYLE_ID);
  if (!css) { el?.remove(); } else {
    if (!el) { el = document.createElement("style"); el.id = STYLE_ID; document.head.appendChild(el); }
    if (el.textContent !== css) el.textContent = css;
  }
  try { if (css) localStorage.setItem(PALETTE_CSS_KEY, css); else localStorage.removeItem(PALETTE_CSS_KEY); } catch { /* private mode */ }
}

/** Inline CSS variables for a preview box, so the console can show a theme before it is saved for everyone. */
export const previewVars = (c: PaletteColors, dark: boolean) => (dark ? darkTokens(c) : lightTokens(c)) as Record<string, string>;
