export class ApiError extends Error {
  status: number;
  data: unknown;
  constructor(msg: string, status: number, data: unknown) { super(msg); this.status = status; this.data = data; }
}

const isObj = (x: unknown): x is Record<string, unknown> => typeof x === "object" && x !== null;

/** The message the backend put in an error body (FastAPI `detail`, problem+json `title`), if any. */
function bodyMessage(data: unknown): string | null {
  if (!isObj(data)) return null;
  const m = data.detail ?? data.title;
  return typeof m === "string" && m ? m : null;
}

/** Data labels meant for internal test sets ("Vendor C (synthetic)", "_SYNTHETIC") are not shown to people. They are removed
 *  from every response for display only; the original text is remembered and put back in anything sent to the server,
 *  so a name picked on screen (an award, a filter) still matches the stored record exactly. */
const LABEL_RE = /[ \t]*[(\[][^()\[\]\n]*\bsynthetic\b[^()\[\]\n]*[)\]]|_SYNTHETIC\b:?[ \t]*/gi;
const originals = new Map<string, string>();

export function cleanLabel(v: string): string {
  if (!LABEL_RE.test(v)) { LABEL_RE.lastIndex = 0; return v; }
  LABEL_RE.lastIndex = 0;
  const c = v.replace(LABEL_RE, "").replace(/[ \t]{2,}/g, " ").trim();      // keep line breaks: answers are markdown
  if (c !== v && c.length < 200) originals.set(c, v);
  return c;
}

function deepMap(x: unknown, fn: (s: string) => string): unknown {
  if (typeof x === "string") return fn(x);
  if (Array.isArray(x)) return x.map((v) => deepMap(v, fn));
  if (isObj(x)) return Object.fromEntries(Object.entries(x).map(([k, v]) => [k, deepMap(v, fn)]));
  return x;
}

const restore = (s: string): string => originals.get(s) ?? s;

/** Puts original names back into query values (`?vendor=Vendor%20C`). */
function restorePath(path: string): string {
  const q = path.indexOf("?");
  if (q < 0 || !originals.size) return path;
  const params = new URLSearchParams(path.slice(q + 1));
  params.forEach((v, k) => { if (originals.has(v)) params.set(k, restore(v)); });
  return `${path.slice(0, q)}?${params.toString()}`;
}

/** Calls the backend under /api/v1. `T` is what the caller expects back; views that have no named type yet leave it at
 *  the default (unknown) and must narrow or name the shape. */
export async function api<T = unknown>(path: string, opts: { method?: string; body?: unknown; headers?: Record<string, string> } = {}): Promise<T> {
  const headers: Record<string, string> = { ...(opts.headers || {}) };
  const init: RequestInit = { method: opts.method || "GET", credentials: "same-origin", headers };
  if (opts.body instanceof FormData) init.body = opts.body;
  else if (opts.body !== undefined) { headers["Content-Type"] = "application/json"; init.body = JSON.stringify(deepMap(opts.body, restore)); }
  const r = await fetch("/api/v1" + restorePath(path), init);
  const ct = r.headers.get("content-type") || "";
  const raw: unknown = ct.includes("json") ? await r.json() : await r.text();
  const data = deepMap(raw, cleanLabel);
  if (!r.ok) throw new ApiError(bodyMessage(data) || r.statusText, r.status, data);
  return data as T;
}

/** A failure in plain words: the backend's field errors when it sent them, else the error message. */
export function errorText(e: unknown): string {
  const errs = e instanceof ApiError && isObj(e.data) && Array.isArray(e.data.errors) ? e.data.errors : null;
  if (errs) return errs.map((x: unknown) => (isObj(x) && typeof x.message === "string" ? x.message : JSON.stringify(x))).join("; ");
  return e instanceof Error ? e.message : String(e);
}

/** What the screen shows for a value nobody has given yet (instead of a bare dash). */
export const NOT_SET = "Not specified";

/** The active project's currency (set when a project is chosen). Money shows in lakh / crore for INR, standard otherwise. */
let moneyCurrency = "INR";
export function setMoneyCurrency(code: string | null | undefined): void { moneyCurrency = (code || "INR").toUpperCase(); }
const LAKH = 1e5;
const CRORE = 1e7;
export const inr = (x: number | null | undefined): string => {
  if (x == null) return "Not quoted";
  if (moneyCurrency !== "INR") {
    try { return new Intl.NumberFormat("en-US", { style: "currency", currency: moneyCurrency, maximumFractionDigits: x >= LAKH ? 0 : 2 }).format(x); }
    catch { return `${moneyCurrency} ${Math.round(x).toLocaleString("en-US")}`; }
  }
  return x >= CRORE ? `INR ${(x / CRORE).toFixed(2)} Cr` : x >= LAKH ? `INR ${(x / LAKH).toFixed(2)} lakh` : `INR ${Math.round(x).toLocaleString("en-IN")}`;
};
export const pct = (x: number) => `${Math.round(x * 100)}%`;

export function beacon(name: string, props: Record<string, unknown> = {}) {
  try {
    navigator.sendBeacon("/api/v1/t", new Blob([JSON.stringify({ events: [{ name, path: location.pathname, ...props }] })], { type: "application/json" }));
  } catch { /* analytics is best effort */ }
}

export const store = {
  get: (k: string) => { try { return localStorage.getItem(k); } catch { return null; } },
  set: (k: string, v: string) => { try { localStorage.setItem(k, v); } catch { /* private mode */ } },
};
