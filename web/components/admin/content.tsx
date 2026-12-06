"use client";
/** Console pages for translated strings and message templates. */
import { useState } from "react";
import { useApp, useLoad } from "@/lib/app";
import { adminApi, Card, useAdmin } from "./common";
import type { MessageTemplate, StringOverride } from "@/lib/types";

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

function StringRow({ r, lang, ro }: { r: StringOverride; lang: string; ro: boolean }) {
  const { toast } = useApp();
  const [v, setV] = useState<string>(r.override ?? "");
  return (<tr><td className="small">{r.english}</td><td className="small">{r.default}</td>
    <td><input value={v} disabled={ro} onChange={(e) => setV(e.target.value)} aria-label={`Override for ${r.english}`} /></td>
    <td><button type="button" className="ghost" disabled={ro} onClick={async () => { await adminApi("/content/strings", { method: "PUT", body: { key: r.key, lang, text: v || null } }); toast("Live in a few seconds."); }}>Save</button></td></tr>);
}

export function Content() {
  const { readOnly } = useAdmin();
  const [lang, setLang] = useState("ta");
  const [rows] = useLoad(() => adminApi<StringOverride[]>(`/content/strings?lang=${lang}`), [lang]);
  return (<><div className="row space"><h1>Content</h1><select className="u-w-auto" value={lang} onChange={(e) => setLang(e.target.value)} aria-label="Language">
    {["ta", "hi", "en"].map((l) => <option key={l}>{l}</option>)}</select></div>
    <p className="small muted">Built-in text per language; an override replaces it everywhere within seconds. Clear an override to reset.</p>
    <Card>{!rows ? <p className="muted">Loading…</p> : <table><thead><tr><th>English</th><th>Built-in</th><th>Override</th><th /></tr></thead><tbody>
      {rows.map((r) => <StringRow key={`${lang}:${r.key}`} r={r} lang={lang} ro={readOnly} />)}</tbody></table>}</Card></>);
}

function TemplateCard({ x }: { x: MessageTemplate }) {
  const { readOnly, setKey } = useAdmin();
  const { toast } = useApp();
  const [subject, setSubject] = useState<string>(x.subject ?? "");
  const [body, setBody] = useState<string>(x.body);
  const [to, setTo] = useState("");
  const [out, setOut] = useState("");
  const payload = { subject: x.subject != null ? subject : null, body };
  const preview = async () => { try { const p = await adminApi<{ subject: string; body: string }>(`/templates/${x.name}/preview`, { method: "POST", body: payload }); setOut(`${p.subject}\n\n${p.body}`); } catch (e) { toast(msg(e), "bad"); } };
  const test = async () => { try { await adminApi(`/templates/${x.name}/test`, { method: "POST", body: { to } }); toast("Test sent."); } catch (e) { toast(msg(e), "bad"); } };
  const save = async () => { if (x.subject != null && !(await setKey(`templates.${x.name}.subject`, subject))) return; await setKey(`templates.${x.name}.body`, body); };
  return (<Card title={x.name}><p className="small muted">Variables: {x.variables.map((v) => `{${v}}`).join(" ")}</p>
    {x.subject != null && <label>Subject<input value={subject} disabled={readOnly} onChange={(e) => setSubject(e.target.value)} /></label>}
    <label>Body<textarea rows={5} value={body} disabled={readOnly} onChange={(e) => setBody(e.target.value)} /></label>
    <div className="row"><button type="button" className="ghost" onClick={preview}>Preview</button>
      <input placeholder="Test to email or phone" className="admin-w240" value={to} onChange={(e) => setTo(e.target.value)} aria-label="Test recipient" />
      <button type="button" className="ghost" disabled={readOnly} onClick={test}>Send test</button><button type="button" disabled={readOnly} onClick={save}>Save</button></div>
    <pre className="small admin-pre">{out}</pre></Card>);
}

export function Templates() {
  const [ts] = useLoad(() => adminApi<MessageTemplate[]>("/templates"), []);
  if (!ts) return <p className="muted">Loading…</p>;
  return <><h1>Templates</h1>{ts.map((x) => <TemplateCard key={x.name} x={x} />)}</>;
}
