"use client";
/** Console page "AI control": the one place to run the AI. Switch it on or off for everyone, save a new key, see the
 *  credit left, and choose per activity whether the AI is used and which model. Every change takes effect within a few
 *  seconds for the whole platform: no environment edit, no redeploy. */
import { useState } from "react";
import { useApp, useLoad } from "@/lib/app";
import { adminApi, Card, Chip, PageHead, useAdmin } from "./common";

export interface AiActivity { key: string; label: string; switch: string; on: boolean; when_off: string; model: string; model_key: string; cost_usd: number }
interface Credit { credit_usd: number; since: string; used_usd: number; left_usd: number | null; billing_url: string; usage_url: string; note: string }
interface ModelOption { model: string; input: number; output: number }
interface Setup { activities: AiActivity[]; credit: Credit; models: ModelOption[] }
interface Overview { mode: { effective: string }; budget: { spent_usd_month: number }; keys: { name: string; state: string; where: string }[] }

const usd = (n: number | null | undefined, dp = 2) => `$${(n ?? 0).toFixed(dp)}`;

function Switch({ on, label, disabled, onChange }: { on: boolean; label: string; disabled?: boolean; onChange: (v: boolean) => void }) {
  return (<label className="switch"><input type="checkbox" checked={on} disabled={disabled} aria-label={label} onChange={(e) => onChange(e.target.checked)} /><span /></label>);
}

function MasterSwitch({ o, reload }: { o: Overview; reload: () => void }) {
  const { readOnly, setKey } = useAdmin();
  const on = o.mode.effective !== "off";
  return (<Card><div className="aic-master">
    <div><h2>AI for the whole platform</h2>
      <p className="muted small">{on ? "On: QUVI uses the AI where the table below allows it." : "Off: every part of QUVI uses its built-in rules. Nothing is sent to an AI provider and nothing is spent."}</p></div>
    <Chip tone={on ? "ok" : "grey"}>{on ? `On (${o.mode.effective})` : "Off — rules only"}</Chip>
    <Switch on={on} label="AI on for everyone" disabled={readOnly} onChange={async (v) => { await setKey("ai.mode", v ? "cloud" : "off"); reload(); }} />
  </div></Card>);
}

function KeyCard({ o, reload }: { o: Overview; reload: () => void }) {
  const { readOnly } = useAdmin();
  const { toast, confirm } = useApp();
  const [val, setVal] = useState("");
  const k = o.keys.find((x) => x.name === "OPENAI_API_KEY");
  const save = async () => {
    if (!val.trim().startsWith("sk-")) { toast("An OpenAI key starts with sk-.", "bad"); return; }
    if (!(await confirm({ title: "Use this OpenAI key?", body: "It replaces the current key for the whole platform within a few seconds. It is stored encrypted and never shown again.", confirmLabel: "Save key" }))) return;
    try { await adminApi("/secrets/OPENAI_API_KEY", { method: "PUT", body: { value: val.trim() } }); setVal(""); toast("Key saved. The AI uses it from now on.", "ok"); reload(); }
    catch (e) { toast(e instanceof Error ? e.message : String(e), "bad"); }
  };
  return (<Card title="OpenAI key">
    <p className="small">Now: <Chip tone={k?.state === "present" ? "ok" : "bad"}>{k?.state === "present" ? `saved (${k.where})` : "missing"}</Chip></p>
    <div className="row"><input type="password" autoComplete="off" placeholder="Paste a new key (sk-…)" value={val} disabled={readOnly} onChange={(e) => setVal(e.target.value)} aria-label="New OpenAI key" />
      <button type="button" disabled={readOnly || !val} onClick={save}>Save key</button></div>
    <p className="small muted">A key saved here wins over the one in the server settings, so a new key works without a redeploy.</p>
  </Card>);
}

function CreditCard({ c, month, reload }: { c: Credit; month: number; reload: () => void }) {
  const { readOnly, setKey } = useAdmin();
  const [amount, setAmount] = useState(String(c.credit_usd || ""));
  const [since, setSince] = useState(c.since);
  const save = async () => { if (await setKey("ai.credit_usd", Number(amount) || 0)) { await setKey("ai.credit_since", since); reload(); } };
  const tone = c.left_usd == null ? "" : c.left_usd < 1 ? "bad" : c.left_usd < 2 ? "warn" : "ok";
  return (<Card title="Credit and spend">
    <div className="aic-kpis">
      <div><span>Credit loaded</span><b>{c.credit_usd ? usd(c.credit_usd) : "not set"}</b></div>
      <div><span>Used{c.since ? ` since ${c.since}` : ""}</span><b>{usd(c.used_usd, 3)}</b></div>
      <div className={tone}><span>Left (estimate)</span><b>{c.left_usd == null ? "—" : usd(c.left_usd)}</b></div>
      <div><span>Spent this month</span><b>{usd(month, 3)}</b></div>
    </div>
    <div className="row aic-credit-form">
      <label>Credit you loaded (USD)<input type="number" min={0} step="1" value={amount} disabled={readOnly} onChange={(e) => setAmount(e.target.value)} /></label>
      <label>Loaded on<input type="date" value={since} disabled={readOnly} onChange={(e) => setSince(e.target.value)} /></label>
      <button type="button" className="ghost" disabled={readOnly} onClick={save}>Save</button>
    </div>
    <p className="small muted">{c.note} <a href={c.billing_url} target="_blank" rel="noreferrer">Exact balance at OpenAI</a> · <a href={c.usage_url} target="_blank" rel="noreferrer">Usage at OpenAI</a></p>
  </Card>);
}

function ActivityRow({ a, models, reload }: { a: AiActivity; models: ModelOption[]; reload: () => void }) {
  const { readOnly, setKey } = useAdmin();
  return (<tr>
    <td><b>{a.label}</b><div className="small muted">Off: {a.when_off}</div></td>
    <td><Switch on={a.on} label={`AI for ${a.label}`} disabled={readOnly} onChange={async (v) => { await setKey(a.switch, v); reload(); }} /></td>
    <td><select value={a.model} disabled={readOnly || !a.on} aria-label={`Model for ${a.label}`} onChange={async (e) => { await setKey(a.model_key, e.target.value); reload(); }}>
      <option value="">Automatic (model for its job)</option>
      {models.map((m) => <option key={m.model} value={m.model}>{m.model.replace(/^[a-z]+\//, "")} · ${m.input}/${m.output} per 1M</option>)}
      {a.model && !models.some((m) => m.model === a.model) && <option value={a.model}>{a.model}</option>}</select></td>
    <td className="num">{usd(a.cost_usd, 3)}</td>
  </tr>);
}

export function AiControl() {
  const [d, err, reload] = useLoad(async () => {
    const [s, o] = await Promise.all([adminApi<Setup>("/ai/setup"), adminApi<Overview>("/ai/overview")]);
    return { s, o };
  }, []);
  if (err) return <p className="err">Could not load the AI settings.</p>;
  if (!d) return <p className="muted">Loading…</p>;
  return (<><PageHead title="AI control" sub="Switch the AI on or off, change the key, watch the credit and pick a model per job. Changes apply to everyone within a few seconds." />
    <MasterSwitch o={d.o} reload={reload} />
    <div className="aic-two"><KeyCard o={d.o} reload={reload} /><CreditCard c={d.s.credit} month={d.o.budget.spent_usd_month} reload={reload} /></div>
    <Card title="Where the AI is used">
      <p className="small muted">Turn the AI off for any job: that job then uses QUVI&apos;s built-in rules. Pick a cheaper model to save credit.</p>
      <div className="admin-tablewrap"><table className="admin-table aic-table"><thead><tr><th>Job</th><th>AI</th><th>Model</th><th className="num">Spent so far</th></tr></thead>
        <tbody>{d.s.activities.map((a) => <ActivityRow key={a.key} a={a} models={d.s.models} reload={reload} />)}</tbody></table></div>
    </Card></>);
}
