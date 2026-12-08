"use client";
/** Console shared helpers: the /api/v1/admin client, the read-only flag, and the confirm-then-save config setter. */
import { createContext, ReactNode, useContext } from "react";
import { api } from "@/lib/api";
import { useApp } from "@/lib/app";

/** A generic console payload; pages use the typed shapes in lib/types.ts. */
export type Rec = Record<string, unknown>;

export const adminApi = <T = Rec,>(path: string, opts: { method?: string; body?: unknown } = {}) => api<T>(`/admin${path}`, opts);

interface AdminCtx { readOnly: boolean; setKey: (key: string, value: unknown) => Promise<boolean> }
const Ctx = createContext<AdminCtx>({ readOnly: true, setKey: async () => false });
export const useAdmin = () => useContext(Ctx);

export function AdminProvider({ readOnly, children }: { readOnly: boolean; children: ReactNode }) {
  const { toast, confirm } = useApp();
  const setKey = async (key: string, value: unknown) => {
    try {
      const pv = await adminApi<{ impact?: string }>(`/config/${encodeURIComponent(key)}/preview`, { method: "POST", body: { value } });
      if (!(await confirm({ title: "Apply this change?", body: String(pv.impact || key), confirmLabel: "Apply" }))) return false;
      const r = await adminApi<{ message?: string }>(`/config/${encodeURIComponent(key)}`, { method: "PUT", body: { value } });
      toast(String(r.message || "Saved."), "ok");
      return true;
    } catch (e) { toast(e instanceof Error ? e.message : String(e), "bad"); return false; }
  };
  return <Ctx.Provider value={{ readOnly, setKey }}>{children}</Ctx.Provider>;
}

export const text = (v: unknown): string => (v == null ? "" : typeof v === "string" ? v : JSON.stringify(v));

export function Kpi({ label, value }: { label: string; value: unknown }) {
  return <div className="card admin-kpi"><div className="muted small">{label}</div><div className="admin-kpi-v">{text(value)}</div></div>;
}

export function KvTable({ data }: { data: Rec }) {
  return <table><tbody>{Object.entries(data).map(([k, v]) => <tr key={k}><td>{k}</td><td className="num">{text(v)}</td></tr>)}</tbody></table>;
}

export function Card({ title, children }: { title?: string; children: ReactNode }) {
  return <div className="card">{title && <h2>{title}</h2>}{children}</div>;
}

export function parseValue(raw: string, type: string): { ok: true; value: unknown } | { ok: false } {
  if (!["int", "float", "bool", "list"].includes(type)) return { ok: true, value: raw };
  try { return { ok: true, value: JSON.parse(raw) }; } catch { return { ok: false }; }
}

/** The same header on every console page: title, one line of help, and actions on the right. */
export function PageHead({ title, sub, children }: { title: string; sub?: string; children?: ReactNode }) {
  return (<header className="adm-head"><div><h1>{title}</h1>{sub && <p className="muted small">{sub}</p>}</div>{children && <div className="adm-head-actions">{children}</div>}</header>);
}

export type Tone = "ok" | "bad" | "warn" | "grey";
export const Chip = ({ tone = "grey", children }: { tone?: Tone; children: ReactNode }) => <span className={`chip ${tone}`}>{children}</span>;

export function Empty({ children }: { children: ReactNode }) {
  return <p className="adm-empty">{children}</p>;
}
