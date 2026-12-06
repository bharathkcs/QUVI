"use client";
/** Console > Colours: the colour theme everyone sees. Saved as site settings (ui.palette, ui.custom_colors,
 *  ui.lock_palette): no code change or deploy; open pages switch within seconds, every other page on its next load. */
import { useState } from "react";
import { useApp, useLoad } from "@/lib/app";
import { colorsFor, DEFAULT_COLORS, lightTokens, PALETTES, PaletteColors, validColors } from "@/lib/palettes";
import { PalettePicker } from "../palette-picker";
import { adminApi, Card, Rec, useAdmin } from "./common";

interface Draft { palette: string; custom: PaletteColors; lock: boolean }

const KEYS = { palette: "ui.palette", custom: "ui.custom_colors", lock: "ui.lock_palette" } as const;
const colorsOf = (d: Draft): PaletteColors => colorsFor(d.palette, d.custom) ?? DEFAULT_COLORS;
const put = (key: string, value: unknown) => adminApi(`/config/${encodeURIComponent(key)}`, { method: "PUT", body: { value } });
const nameOf = (d: Draft) => (d.palette === "custom" ? "Custom" : PALETTES.find((p) => p.key === d.palette)?.label ?? d.palette);

export function Colours() {
  const [cfg, , reload] = useLoad(() => adminApi<Rec>("/config"), []);
  if (!cfg) return <p className="muted">Loading…</p>;
  const custom = cfg[KEYS.custom];
  const saved: Draft = {
    palette: String(cfg[KEYS.palette] ?? "quvi"),
    custom: validColors(custom) ? custom : DEFAULT_COLORS,
    lock: cfg[KEYS.lock] === true,
  };
  return <ColoursForm key={JSON.stringify(saved)} saved={saved} onSaved={reload} />;
}

function ColoursForm({ saved, onSaved }: { saved: Draft; onSaved: () => void }) {
  const { readOnly } = useAdmin();
  const { toast, confirm, reloadConfig } = useApp();
  const [d, setD] = useState<Draft>(saved);
  const [busy, setBusy] = useState(false);
  const changed = JSON.stringify(d) !== JSON.stringify(saved);

  const save = async () => {
    if (!(await confirm({ title: "Change the colours for everyone?", confirmLabel: "Save for everyone",
      body: `Everyone using QUVI will see “${nameOf(d)}”${d.lock ? " and cannot pick their own colours" : ""}. Open pages switch within a few seconds.` }))) return;
    setBusy(true);
    try {
      // custom colours first, so a page that reloads between the two saves never sees "custom" with old colours
      if (JSON.stringify(d.custom) !== JSON.stringify(saved.custom)) await put(KEYS.custom, d.custom);
      if (d.palette !== saved.palette) await put(KEYS.palette, d.palette);
      if (d.lock !== saved.lock) await put(KEYS.lock, d.lock);
      await reloadConfig();                                            // this page repaints too, without a reload
      toast("Saved. Everyone now sees the new colours.", "ok");
      onSaved();
    } catch (e) { toast(e instanceof Error ? e.message : String(e), "bad"); } finally { setBusy(false); }
  };
  const off = readOnly || busy;

  return (<>
    <h1>Colours</h1>
    <p className="muted">Pick the colour theme for the whole platform. It applies to every person and every page, with no code change
      or deploy. Status colours (fine, attention, critical) stay the same in every theme so their meaning never changes.</p>
    <Card title="Colour theme for everyone">
      <PalettePicker label="Colour theme for everyone" value={d.palette} disabled={off}
        onChange={(palette) => setD({ ...d, palette })} custom={d.custom} onCustom={(custom) => setD({ ...d, custom, palette: "custom" })} />
    </Card>
    <Card title="Preview">
      <Preview colors={colorsOf(d)} />
      <p className="small muted">Dark mode gets matching lighter shades automatically, and text colours are adjusted so they stay easy to read.</p>
    </Card>
    <Card title="Personal colours">
      <label className="row"><input type="checkbox" checked={d.lock} disabled={off} onChange={(e) => setD({ ...d, lock: e.target.checked })} />
        Everyone sees these colours (hide the colour choice in each person&apos;s Settings)</label>
      <p className="small muted">When this is off, people follow these colours unless they pick their own theme in Settings &gt; Appearance.</p>
    </Card>
    <div className="row">
      <button type="button" disabled={off || !changed} onClick={save}>{busy ? "Saving…" : "Save for everyone"}</button>
      <button type="button" className="ghost" disabled={off || !changed} onClick={() => setD(saved)}>Undo changes</button>
      <button type="button" className="ghost" disabled={off} onClick={() => setD({ ...d, palette: "quvi" })}>Back to QUVI default</button>
      {readOnly && <span className="small muted">Read-only access: you can preview but not save.</span>}
    </div>
  </>);

}

/** A small mock of the app painted with the draft theme (inline CSS variables), so nothing changes before Save. */
function Preview({ colors }: { colors: PaletteColors }) {
  return (
    <div className="pal-preview" style={lightTokens(colors)} aria-label="Preview of the colour theme" role="img">
      <div className="pal-preview-band"><span className="logo">Q</span>QUVI</div>
      <div className="pal-preview-body">
        <div className="pal-preview-bar" />
        <div className="pal-preview-row"><span className="pal-preview-tab">Selected tab</span><span className="pal-preview-link">A link</span></div>
        <div className="pal-preview-row"><span className="pal-preview-btn">Main button</span><span className="pal-preview-ghost">Second button</span></div>
      </div>
    </div>);
}
