"use client";
/** Console pages for agents, features, rules and settings, and ML models. */
import { useState } from "react";
import { useApp, useLoad } from "@/lib/app";
import { adminApi, Card, Kpi, parseValue, Rec, text, useAdmin } from "./common";
import type { AdminAgent, AdminOverview, ConfigSetting, MlModelCard } from "@/lib/types";
import { AuditTable } from "./activity";

export function Overview() {
  const [o] = useLoad(() => adminApi<AdminOverview>("/overview"), []);
  if (!o) return <p className="muted">Loading…</p>;
  const tiles: [string, unknown][] = [["Active users today", o.active_users_today], ["Users", o.users], ["Projects", o.projects], ["Runs today", o.runs_today],
    ["Failed runs", o.failed_runs_today], ["Open alerts", o.open_alerts], ["Ask-why questions", o.ask_questions], ["Pending decisions", o.pending_decisions], ["LLM cost (USD)", o.llm_cost_usd]];
  return (<><h1>Overview</h1><div className="grid g3">{tiles.map(([k, v]) => <Kpi key={k} label={k} value={v} />)}</div>
    <Card title="Last changes"><AuditTable rows={o.recent_changes} reload={() => {}} /></Card></>);
}

function SettingRow({ k, v }: { k: string; v: unknown }) {
  const { readOnly, setKey } = useAdmin();
  const [val, setVal] = useState(text(v));
  return (<label>{k}<div className="row"><input value={val} onChange={(e) => setVal(e.target.value)} disabled={readOnly} className="admin-w160" aria-label={k} />
    <button type="button" className="ghost" disabled={readOnly} onClick={() => { let x: unknown = val; try { x = JSON.parse(val); } catch { /* plain text */ } setKey(`${k}`, x); }}>Save</button></div></label>);
}

export function Agents() {
  const { readOnly, setKey } = useAdmin();
  const [a, , reload] = useLoad(() => adminApi<AdminAgent[]>("/agents"), []);
  if (!a) return <p className="muted">Loading…</p>;
  return (<><h1>Agents</h1>{a.map((x) => (
    <Card key={x.code}><div className="row space"><b>{x.code} {x.name}</b>
      <select className="u-w-auto" value={x.mode} disabled={readOnly} aria-label={`${x.name} mode`}
        onChange={async (e) => { if (!(await setKey(`agents.${x.code}.mode`, e.target.value))) reload(); else reload(); }}>
        {["enabled", "paused", "manual", "disabled"].map((m) => <option key={m}>{m}</option>)}</select></div>
      {Object.entries(x.settings).map(([k, v]) => <SettingRow key={k} k={k} v={v} />)}</Card>))}</>);
}

export function Features() {
  const { readOnly, setKey } = useAdmin();
  const [f, , reload] = useLoad(() => adminApi<Record<string, boolean>>("/features"), []);
  if (!f) return <p className="muted">Loading…</p>;
  return (<><h1>Features</h1><Card>{Object.entries(f).map(([k, v]) => (
    <label key={k} className="row"><input type="checkbox" checked={!!v} disabled={readOnly}
      onChange={async (e) => { await setKey(`features.${k}`, e.target.checked); reload(); }} /> {k.replace(/_/g, " ")}</label>))}</Card></>);
}

function SettingField({ r, value }: { r: ConfigSetting; value: unknown }) {
  const { readOnly, setKey } = useAdmin();
  const { toast } = useApp();
  const init = r.type === "list" ? JSON.stringify(value, null, 1) : text(value);
  const [val, setVal] = useState(r.type === "bool" ? String(!!value) : init);
  const off = readOnly || !!r.locked;
  const save = () => { const p = parseValue(val, r.type); if (!p.ok) { toast("Not a valid value.", "bad"); return; } setKey(r.key, p.value); };
  const input = r.type === "text" || r.type === "list" ? <textarea rows={r.type === "list" ? 6 : 3} value={val} disabled={off} onChange={(e) => setVal(e.target.value)} aria-label={r.key} />
    : r.type === "enum" ? <select className="u-w-auto" value={val} disabled={off} onChange={(e) => setVal(e.target.value)} aria-label={r.key}>{(r.options ?? []).map((o) => <option key={o}>{o}</option>)}</select>
    : r.type === "bool" ? <select className="u-w-auto" value={val} disabled={readOnly} onChange={(e) => setVal(e.target.value)} aria-label={r.key}><option>true</option><option>false</option></select>
    : <input value={val} disabled={off} onChange={(e) => setVal(e.target.value)} aria-label={r.key} />;
  return (<label>{r.description} <span className="mono">{r.key}</span>{r.min != null ? <span className="small"> ({r.min}–{r.max})</span> : null}{r.locked ? " · locked by environment" : ""}
    <div className="row">{input}<button type="button" className="ghost" disabled={off} onClick={save}>Save</button></div></label>);
}

export function Settings() {
  const [d] = useLoad(async () => { const [reg, cfg] = await Promise.all([adminApi<ConfigSetting[]>("/config/registry"), adminApi<Rec>("/config")]); return { reg, cfg }; }, []);
  if (!d) return <p className="muted">Loading…</p>;
  const rows = d.reg.filter((r) => !r.key.startsWith("agents.") && !r.key.startsWith("features."));
  const cats = [...new Set(rows.map((r) => r.category))];
  return (<><h1>Rules and settings</h1>{cats.map((c) => (
    <Card key={c} title={c}>{rows.filter((r) => r.category === c).map((r) => <SettingField key={r.key} r={r} value={d.cfg[r.key]} />)}</Card>))}</>);
}

export function Models() {
  const { readOnly } = useAdmin();
  const { toast } = useApp();
  const [m, , reload] = useLoad(() => adminApi<MlModelCard[]>("/ml-models"), []);
  if (!m) return <p className="muted">Loading…</p>;
  const act = async (fn: () => Promise<unknown>) => { try { await fn(); reload(); } catch (e) { toast(e instanceof Error ? e.message : String(e), "bad"); } };
  return (<><h1>ML models</h1>{m.map((c) => (
    <Card key={c.name}><div className="row space"><b>{c.name}@{c.version}</b>
      <span><span className={`chip ${c.passed_gate ? "ok" : "bad"}`}>{c.passed_gate ? "gate passed" : "gate failed"}</span> <span className={`chip ${c.active ? "ok" : ""}`}>{c.active ? "active" : "inactive"}</span></span></div>
      <p className="small mono">{JSON.stringify(c.metrics)}</p><p className="small muted">{c.limitations}</p>
      <div className="row"><button type="button" className="ghost" disabled={readOnly} onClick={() => act(() => adminApi(`/ml-models/${c.name}`, { method: "PATCH", body: { active: !c.active } }))}>{c.active ? "Deactivate" : "Activate"}</button>
        <button type="button" className="ghost" disabled={readOnly} onClick={() => act(() => adminApi(`/ml-models/${c.name}/retrain`, { method: "POST" }))}>Retrain</button></div></Card>))}</>);
}
