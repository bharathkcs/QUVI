"use client";
/** Colour theme picker, shared by Settings (this person) and the console (everyone): theme cards plus a custom option
 *  with one colour picker per part. Each card shows the theme's three colours as a strip. */
import { Icon } from "./icons";
import { DEFAULT_COLORS, isHex, PALETTE_PARTS, PALETTES, PaletteColors } from "@/lib/palettes";

interface Option { key: string; label: string; colors: PaletteColors }

export interface PalettePickerProps {
  label: string;
  value: string;
  onChange: (key: string) => void;
  custom: PaletteColors;
  onCustom: (c: PaletteColors) => void;
  /** Shown as a first "follow the site" option when given (Settings only). */
  site?: { label: string; colors: PaletteColors | null };
  disabled?: boolean;
  t?: (s: string) => string;
}

const strip = (c: PaletteColors) => ({ background: `linear-gradient(90deg, ${c.action} 0 45%, ${c.primary} 45% 78%, ${c.shell} 78% 100%)` });

export function PalettePicker({ label, value, onChange, custom, onCustom, site, disabled, t = (s) => s }: PalettePickerProps) {
  const options: Option[] = [
    ...(site ? [{ key: "site", label: site.label, colors: site.colors ?? DEFAULT_COLORS }] : []),
    ...PALETTES.map((p) => ({ key: p.key, label: p.label, colors: p.colors })),
    { key: "custom", label: t("Custom (pick your own)"), colors: custom },
  ];
  return (
    <div className="pal">
      <div className="pal-grid" role="radiogroup" aria-label={label}>{options.map((o) => (
        <button key={o.key} type="button" role="radio" aria-checked={value === o.key} className="pal-opt" disabled={disabled}
          onClick={() => onChange(o.key)}>
          <span className="pal-strip" style={strip(o.colors)} aria-hidden="true" />
          <span className="pal-name">{value === o.key && <Icon name="check" size={14} />}{o.label}</span>
        </button>))}</div>
      {value === "custom" && (
        <div className="pal-custom">{PALETTE_PARTS.map((p) => (
          <label key={p.key} className="pal-part">
            <input type="color" value={custom[p.key]} disabled={disabled} aria-label={t(p.label)}
              onChange={(e) => { if (isHex(e.target.value)) onCustom({ ...custom, [p.key]: e.target.value.toLowerCase() }); }} />
            <span><b>{t(p.label)}</b><span className="small muted">{t(p.hint)}</span></span>
            <code className="small">{custom[p.key]}</code>
          </label>))}</div>)}
    </div>);
}
