"use client";
/** Vendor bid portal (UJ-04): token-scoped, no sign-in. */
import { FormEvent, useCallback, useEffect, useState } from "react";
import type { PortalData, PortalReceipt } from "@/lib/models";

type Scope = Record<string, { treatment: string; amount?: number }>;
interface FieldError { field: string; message: string }

/** The bid-portal data for a token; `reload` fetches it again. null means the link is not valid. */
function usePortal(token: string): [PortalData | null | undefined, () => void] {
  const [p, setP] = useState<PortalData | null | undefined>(undefined);
  const [n, setN] = useState(0);
  useEffect(() => { document.documentElement.dataset.theme = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"; document.title = "Submit your bid"; }, []);
  useEffect(() => {
    let live = true;
    fetch(`/api/v1/portal/${token}`).then(async (r) => { const v: PortalData | null = r.ok ? await r.json() : null; if (live) setP(v); });
    return () => { live = false; };
  }, [token, n]);
  const reload = useCallback(() => setN((x) => x + 1), []);
  return [p, reload];
}

/** "(2d 3h 10m left)" until the deadline; reloads the portal once it passes. */
function useCountdown(p: PortalData | null | undefined, reload: () => void): string {
  const [left, setLeft] = useState("");
  useEffect(() => {
    if (!p?.closes_at || p.closed) return;
    const closes = new Date(p.closes_at).getTime();
    const tick = () => {
      const ms = closes - Date.now();
      if (ms <= 0) { reload(); return; }
      setLeft(`(${Math.floor(ms / 864e5)}d ${Math.floor(ms / 36e5) % 24}h ${Math.floor(ms / 6e4) % 60}m left)`);
    };
    const first = setTimeout(tick, 0), iv = setInterval(tick, 30000);
    return () => { clearTimeout(first); clearInterval(iv); };
  }, [p, reload]);
  return left;
}

/** Builds the multipart body of a bid from the form, the scope choices and the price schedule. */
function bidBody(form: HTMLFormElement, p: PortalData, scope: Scope): FormData {
  const fd = new FormData(form);
  const sc = Object.fromEntries(p.scope_lines.map((l) => [l.code, scope[l.code] || { treatment: "included" }]));
  fd.set("scope", JSON.stringify(sc));
  if (!(fd.getAll("files")[0] as File)?.size) fd.delete("files");
  if ((p.boq_lines || []).length) fd.set("lines", JSON.stringify((p.boq_lines ?? []).map((b) => ({ item_no: b.item_no, price: Number(fd.get(`boq_price_${b.item_no}`)),
    lead_time_weeks: Number(fd.get(`boq_lead_${b.item_no}`)), basis: String(fd.get(`boq_basis_${b.item_no}`) || "") }))));
  for (const k of [...fd.keys()]) if (k.startsWith("boq_")) fd.delete(k);
  return fd;
}

const errorLine = (j: { errors?: FieldError[]; detail?: string; title?: string }): string =>
  (j.errors ? j.errors.map((x) => `${x.field}: ${x.message}`).join("; ") : j.detail || j.title || "");

function ScopeTable({ p, scope, setScope }: { p: PortalData; scope: Scope; setScope: (s: Scope) => void }) {
  return (
    <table><tbody>{p.scope_lines.map((l) => {
      const s = scope[l.code] || { treatment: "included" };
      return (
        <tr key={l.code}><td>{l.description}</td><td>
          <select className="u-w-auto" data-scope={l.code} aria-label={`${l.description} treatment`}
            value={s.treatment} onChange={(e) => setScope({ ...scope, [l.code]: { treatment: e.target.value, amount: s.amount } })}>
            <option value="included">Included</option><option value="excluded">Excluded</option><option value="priced_separately">Priced separately</option></select></td>
          <td>{s.treatment === "priced_separately" && <input type="number" min={0} data-amt={l.code} aria-label={`${l.description} amount`}
            placeholder="Amount" onChange={(e) => setScope({ ...scope, [l.code]: { ...s, amount: +e.target.value } })} />}</td>
        </tr>);
    })}</tbody></table>
  );
}

function BoqTable({ lines }: { lines: NonNullable<PortalData["boq_lines"]> }) {
  return (
    <><h3>Price schedule (RFQ lines)</h3><table><thead><tr><th>Item</th><th>Qty</th><th>Unit rate</th><th>Lead time (weeks)</th><th>Price basis</th></tr></thead><tbody>
      {lines.map((b) => <tr key={b.item_no}><td>{b.item_no}. {b.item}</td><td>{b.qty} {b.unit}</td>
        <td><input type="number" min={0.01} step="any" required name={`boq_price_${b.item_no}`} aria-label={`${b.item} unit rate`} /></td>
        <td><input type="number" min={0.1} step="any" required name={`boq_lead_${b.item_no}`} aria-label={`${b.item} lead time in weeks`} /></td>
        <td><input maxLength={60} required placeholder="e.g. FOR site" name={`boq_basis_${b.item_no}`} aria-label={`${b.item} price basis`} /></td></tr>)}</tbody></table></>
  );
}

function BidFields() {
  return (
    <div className="grid g2">
      <label>Company legal name<input name="legal_name" required minLength={2} /></label><label>GSTIN or tax ID<input name="tax_id" /></label>
      <label>Contact person<input name="contact_person" required /></label><label>Phone<input name="phone" required /></label>
      <label>Total price<input name="total_price" type="number" min={1} step="any" required /></label><label>Currency<input name="currency" defaultValue="INR" maxLength={3} /></label>
      <label>Delivery (weeks after approved drawings)<input name="delivery_weeks" type="number" min={1} required /></label>
      <label>Price validity (days)<input name="validity_days" type="number" min={1} required /></label></div>
  );
}

interface BidFormProps { p: PortalData; token: string; onReceipt: (r: PortalReceipt) => void; reload: () => void }

function BidForm({ p, token, onReceipt, reload }: BidFormProps) {
  const [scope, setScope] = useState<Scope>({});
  const [err, setErr] = useState("");
  const submit = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const r = await fetch(`/api/v1/portal/${token}/submit`, { method: "POST", body: bidBody(e.currentTarget, p, scope) });
    const j = await r.json();
    if (!r.ok) { setErr(errorLine(j)); return; }
    setErr(""); onReceipt(j); window.scrollTo(0, 0); setTimeout(reload, 4000);
  };
  return (
    <form className="card" id="bid" onSubmit={submit}>
      <h2>Your bid</h2><BidFields />
      <h3>Scope checklist</h3><ScopeTable p={p} scope={scope} setScope={setScope} />
      {(p.boq_lines || []).length > 0 && <BoqTable lines={p.boq_lines ?? []} />}
      {(p.language_options || []).length > 0 && <label>Language for order confirmation<select name="preferred_language" className="u-w-auto">
        {(p.language_options ?? []).map((o) => <option key={o.code} value={o.code}>{o.label}</option>)}</select></label>}
      <label className="u-mt-12">Files (PDF, DOCX, XLSX, images, ZIP; max 50 MB each)<input type="file" name="files" multiple /></label>
      <div className="err" id="err">{err}</div><button>Submit bid</button></form>
  );
}

function QuestionForm({ token }: { token: string }) {
  const [asked, setAsked] = useState(false);
  if (asked) return <div className="card"><p>Thank you. Your question has been sent to the buyer.</p></div>;
  const send = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const r = await fetch(`/api/v1/portal/${token}/question`, { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question: new FormData(e.currentTarget).get("question") }) });
    if (r.ok) setAsked(true);
  };
  return (
    <form className="card" id="q" onSubmit={send}>
      <h2>Ask a clarification question</h2><textarea name="question" rows={3} minLength={5} required aria-label="Question" /><button className="ghost">Send question</button></form>
  );
}

function PortalHead({ p, left }: { p: PortalData; left: string }) {
  return (
    <>
      <div className="hero"><div className="overline">{p.project} · {p.package.rfq_ref}</div><h1>{p.package.title}</h1><p>Request for quotation for <b>{p.vendor}</b></p></div>
      <div className={`card ${p.closed ? "badbox" : "rec"}`}>{p.closed ? <b>Bidding has closed.</b> : <>Bids close <b>{p.closes_at ? new Date(p.closes_at).toLocaleString() : "—"}</b> <span id="cd"
        className="muted">{left}</span></>}</div>
    </>
  );
}

function PortalRecords({ p, token }: { p: PortalData; token: string }) {
  return (
    <>
      {p.spec_files.length > 0 && <div className="card"><h2>Specification</h2>{p.spec_files.map((f) => <div key={f.id}>
        <a href={`/api/v1/portal/${token}/files/${f.id}`}>{f.filename}</a></div>)}</div>}
      {p.submissions.length > 0 && <div className="card">
        <h2>Your submissions</h2>{p.submissions.map((s) =>
          <div key={s.version}>Version {s.version} · receipt <span className="mono">{s.receipt_no}</span> · {new Date(s.received_at).toLocaleString()}</div>)}
        <p className="small muted">You may replace your bid before the deadline; every version is kept.</p></div>}
    </>
  );
}

export function PortalView({ token }: { token: string }) {
  const [p, reload] = usePortal(token);
  const [rcpt, setRcpt] = useState<PortalReceipt | null>(null);
  const left = useCountdown(p, reload);
  if (p === undefined) return <div className="stack"><div className="sk sk-60" /><div className="sk sk-300" /></div>;
  if (p === null) return <div className="card badbox u-mt-40"><h1 className="u-mb-8">This bid link is not valid</h1><p className="muted">Please contact the buyer for a new link.</p></div>;
  return (
    <>{rcpt && <div className="card rec">
      <h2>Bid received</h2>Receipt <b className="mono">{rcpt.receipt_no}</b> · version {rcpt.version} · {new Date(rcpt.received_at).toLocaleString()}. A copy has been emailed to you.</div>}
      <PortalHead p={p} left={left} />
      <PortalRecords p={p} token={token} />
      {!p.closed && <><BidForm p={p} token={token} onReceipt={setRcpt} reload={reload} /><QuestionForm token={token} /></>}
      {p.clarifications.length > 0 && <div className="card"><h2>Clarifications shared with all bidders</h2>{p.clarifications.map((c, i) => <p key={i}>
        <b>Q:</b> {c.question}<br /><b>A:</b> {c.answer}</p>)}</div>}
    </>);
}
