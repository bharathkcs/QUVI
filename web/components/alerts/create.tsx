"use client";
/** "Create an alert": record a disruption the feeds did not catch, or try a what-if ("what if this route adds 20 days?").
 *  It becomes a real project alert (bell, home page, this list) with an estimated impact on each affected item. */
import { FormEvent, useEffect, useRef, useState } from "react";
import { api, errorText } from "@/lib/api";
import { useApp } from "@/lib/app";
import type { ItemRow } from "@/lib/models";
import { Icon } from "../icons";
import { CATEGORIES, CustomAlert, SEV_LABEL, sevBand, ScenarioKind } from "./model";

interface Props { items: ItemRow[]; kind: ScenarioKind; onClose: () => void; onCreated: (a: CustomAlert) => void }

const DAY_PRESETS = [0, 7, 14, 30, 60];

function useModalKeys(onClose: () => void) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    ref.current?.querySelector<HTMLElement>("input,select,textarea")?.focus();
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("keydown", esc); prev?.focus(); };
  }, [onClose]);
  return ref;
}

function ItemPicker({ items, picked, setPicked }: { items: ItemRow[]; picked: string[]; setPicked: (v: string[]) => void }) {
  const { t } = useApp();
  if (!items.length) return <p className="small muted">{t("This project has no equipment yet.")}</p>;
  const flip = (c: string) => setPicked(picked.includes(c) ? picked.filter((x) => x !== c) : [...picked, c]);
  return (
    <div className="sc-items" role="group" aria-label={t("Equipment affected")}>
      {items.map((i) => (
        <label key={i.id} className={`sc-item ${picked.includes(i.code) ? "on" : ""}`}>
          <input type="checkbox" checked={picked.includes(i.code)} onChange={() => flip(i.code)} />
          <span className="u-min0"><b className="mono">{i.code}</b> <span className="small">{i.name}</span>
            {(i.route || []).length > 0 && <span className="small muted block">{(i.route || []).join(" → ")}</span>}</span>
        </label>))}
    </div>);
}

function SeverityField({ sev, setSev }: { sev: number; setSev: (n: number) => void }) {
  const { t } = useApp();
  const band = sevBand(sev);
  return (
    <label className="sc-sev">{t("How serious is it?")} <span className={`al-tag ${band}`}>{sev}/10 · {t(SEV_LABEL[band])}</span>
      <input type="range" name="severity" min={1} max={10} value={sev} onChange={(e) => setSev(Number(e.target.value))} aria-valuetext={`${sev} ${t(SEV_LABEL[band])}`} />
      <span className="sc-scale small muted"><span>{t("Minor")}</span><span>{t("Critical")}</span></span>
    </label>);
}

function bodyOf(f: FormData, kind: ScenarioKind, sev: number, days: number, picked: string[]) {
  const s = (k: string) => String(f.get(k) || "").trim();
  return { kind, title: s("title"), description: s("description"), location: s("location"), category: s("category") || "other",
    severity: sev, extra_days: days, affected_items: picked, notes: s("notes") };
}

function DialogHead({ kind, onClose }: { kind: ScenarioKind; onClose: () => void }) {
  const { t } = useApp();
  return (
    <header className="sc-head">
      <span className="ptile lg violet"><Icon name={kind === "what_if" ? "sliders" : "flag"} size={20} /></span>
      <div className="grow"><h2 id="sc-title">{t(kind === "what_if" ? "Try a what-if scenario" : "Create an alert")}</h2>
        <p className="small muted">{t(kind === "what_if" ? "See what a delay would do to your equipment before it happens."
          : "Record a disruption you heard about. Everyone on the project sees it.")}</p></div>
      <button type="button" className="icon" onClick={onClose} aria-label={t("Close")}><Icon name="close" /></button>
    </header>);
}

/** "Expected extra delay": preset day buttons plus a custom number. */
function DelayField({ days, setDays }: { days: number; setDays: (d: number) => void }) {
  const { t } = useApp();
  return (
    <div className="u-span-all"><span className="sc-lab">{t("Expected extra delay")}</span>
      <div className="sc-days">{DAY_PRESETS.map((d) => <button key={d} type="button" className={days === d ? "on" : ""} aria-pressed={days === d} onClick={() => setDays(d)}>
        {d ? `+${d} ${t("days")}` : t("None")}</button>)}
        <label className="sc-days-own"><span className="sr-only">{t("Days")}</span><input type="number" min={0} max={365} value={days}
          onChange={(e) => setDays(Math.max(0, Math.min(365, Number(e.target.value) || 0)))} />{t("days")}</label></div></div>);
}

export function CreateAlertDialog({ items, kind: initialKind, onClose, onCreated }: Props) {
  const { t, project } = useApp();
  const ref = useModalKeys(onClose);
  const [kind, setKind] = useState<ScenarioKind>(initialKind);
  const [sev, setSev] = useState(6);
  const [days, setDays] = useState(14);
  const [picked, setPicked] = useState<string[]>([]);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const body = bodyOf(new FormData(e.currentTarget), kind, sev, days, picked);
    if (body.title.length < 3) { setErr(t("Give it a short title (at least 3 characters).")); return; }
    setBusy(true); setErr("");
    try { onCreated(await api<CustomAlert>(`/projects/${project?.id ?? ""}/alerts/custom`, { method: "POST", body })); }
    catch (er) { setErr(errorText(er)); setBusy(false); }
  };
  return (
    <>
      <div className="scrim" onClick={onClose} aria-hidden="true" />
      <div className="sc-modal" role="dialog" aria-modal="true" aria-labelledby="sc-title" ref={ref}>
        <form onSubmit={submit} noValidate>
          <DialogHead kind={kind} onClose={onClose} />
          <div className="sc-kind" role="radiogroup" aria-label={t("Type")}>
            {(["alert", "what_if"] as const).map((k) => <button key={k} type="button" role="radio" aria-checked={kind === k} className={kind === k ? "on" : ""}
              onClick={() => setKind(k)}><Icon name={k === "alert" ? "bell" : "sliders"} size={15} />{t(k === "alert" ? "Real disruption" : "What-if")}</button>)}
          </div>
          <div className="sc-body">
            <label className="u-span-all">{t("Title")}<input name="title" required maxLength={140} placeholder={t("For example: Dock strike at Chennai Port")} /></label>
            <label className="u-span-all">{t("What happened")}<textarea name="description" rows={2} maxLength={1000} placeholder={t("A sentence or two, in your words")} /></label>
            <label>{t("Where")}<input name="location" maxLength={120} placeholder={t("Port, route, city or factory")} /></label>
            <label>{t("Kind of disruption")}<select name="category" defaultValue="other">{CATEGORIES.map((c) => <option key={c.key} value={c.key}>{t(c.label)}</option>)}</select></label>
            <div className="u-span-all"><SeverityField sev={sev} setSev={setSev} /></div>
            <DelayField days={days} setDays={setDays} />
            <div className="u-span-all"><span className="sc-lab">{t("Equipment affected")} <span className="muted small">({picked.length} {t("chosen")})</span></span>
              <ItemPicker items={items} picked={picked} setPicked={setPicked} /></div>
            <label className="u-span-all">{t("Notes (optional)")}<textarea name="notes" rows={2} maxLength={1000} placeholder={t("Who told you, what to watch, next check")} /></label>
          </div>
          <div className="err sc-err" role="alert">{err}</div>
          <footer className="sc-foot"><button type="button" className="ghost" onClick={onClose}>{t("Cancel")}</button>
            <button id="sc-save" disabled={busy}><Icon name="check" size={15} />{busy ? t("Saving…") : t(kind === "what_if" ? "Run what-if" : "Create alert")}</button></footer>
        </form>
      </div>
    </>);
}
