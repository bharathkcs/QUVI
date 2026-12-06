"use client";
/** One box in the top bar: type to find a package, item or page, or press Enter to ask the assistant. */
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "@/lib/api";
import { Project, useApp } from "@/lib/app";
import { packageStage } from "@/lib/humanize";
import { useAssistant } from "./assistant";
import { Icon, IconName, NAV_ICON } from "./icons";
import { NavItem, navLabel, ROUTES } from "./nav";

interface SearchPackage { id: string; code: string; title: string; status: string }
interface SearchItem { id: string; code: string; name: string; vendor?: string | null }
interface SearchData { projectId: string; pks: SearchPackage[]; its: SearchItem[] }
interface Hit { key: string; label: string; sub: string; icon: IconName; go: () => void }

/** Packages and items of the current project, fetched the first time the box is focused. Data of another project is ignored. */
function useSearchData(project: Project | null) {
  const [loaded, setLoaded] = useState<SearchData | null>(null);
  const data = loaded && loaded.projectId === project?.id ? loaded : null;
  const load = () => {
    if (data || !project) return;
    const projectId = project.id;
    Promise.all([api<SearchPackage[]>(`/projects/${projectId}/packages`).catch(() => []), api<SearchItem[]>(`/projects/${projectId}/items`).catch(() => [])])
      .then(([pks, its]) => setLoaded({ projectId, pks, its }));
  };
  return { data, load };
}

function useHits(needle: string, data: SearchData | null, nav: NavItem[]): Hit[] {
  const { t } = useApp();
  const router = useRouter();
  return useMemo(() => {
    if (!needle) return [];
    const out: Hit[] = [];
    for (const p of data?.pks || []) if (`${p.code} ${p.title}`.toLowerCase().includes(needle))
      out.push({ key: `p${p.id}`, label: `${p.code} · ${p.title}`, sub: `${t("Package")} · ${t(packageStage(p.status).label)}`, icon: "package", go: () => router.push(`/package/?id=${p.id}`) });
    for (const i of data?.its || []) if (`${i.code} ${i.name} ${i.vendor || ""}`.toLowerCase().includes(needle))
      out.push({ key: `i${i.id}`, label: `${i.code} · ${i.name}`, sub: `${t("Equipment")}${i.vendor ? ` · ${i.vendor}` : ""}`, icon: "truck", go: () => router.push(`/item/?id=${i.id}`) });
    for (const n of nav) if (t(navLabel(n)).toLowerCase().includes(needle))
      out.push({ key: `n${n.key}`, label: t(navLabel(n)), sub: t("Page"), icon: NAV_ICON[n.key] || "layers", go: () => router.push(ROUTES[n.key] || "/") });
    return out.slice(0, 6);
  }, [needle, data, nav, t, router]);
}

/** Close a popup on a click outside `ref` while `active`. */
function useOutsideClose(ref: React.RefObject<HTMLElement | null>, active: boolean, close: () => void) {
  useEffect(() => {
    if (!active) return;
    const off = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) close(); };
    document.addEventListener("mousedown", off);
    return () => document.removeEventListener("mousedown", off);
  }, [ref, active, close]);
}

interface PopProps { q: string; hits: Hit[]; sel: number; setSel: (n: number) => void; run: (i: number) => void }

function OmniPop({ q, hits, sel, setSel, run }: PopProps) {
  const { t } = useApp();
  return (
    <div className="omni-pop" id="omni-pop" role="listbox">
      <button type="button" role="option" aria-selected={sel === 0} className={sel === 0 ? "on" : ""} onMouseEnter={() => setSel(0)} onClick={() => run(0)}>
        <span className="ptile accent"><Icon name="sparkles" size={14} /></span>
        <span className="grow"><b>{t("Ask the assistant")}</b><span className="d">“{q.trim()}”</span></span><kbd>Enter</kbd></button>
      {hits.length > 0 && <div className="omni-label">{t("Go to")}</div>}
      {hits.map((h, i) => (
        <button key={h.key} type="button" role="option" aria-selected={sel === i + 1} className={sel === i + 1 ? "on" : ""} onMouseEnter={() => setSel(i + 1)} onClick={() => run(i + 1)}>
          <span className="ptile grey"><Icon name={h.icon} size={14} /></span><span className="grow"><b>{h.label}</b><span className="d">{h.sub}</span></span></button>))}
    </div>
  );
}

export function OmniBox({ nav }: { nav: NavItem[] }) {
  const { t, project } = useApp();
  const { ask } = useAssistant();
  const [q, setQ] = useState("");
  const [focus, setFocus] = useState(false);
  const [sel, setSel] = useState(0);
  const box = useRef<HTMLFormElement>(null);
  const { data, load } = useSearchData(project);
  const needle = q.trim().toLowerCase();
  const hits = useHits(needle, data, nav);
  useOutsideClose(box, focus, () => setFocus(false));
  const run = (i: number) => {
    if (i === 0 || !hits[i - 1]) ask(q); else hits[i - 1].go();
    setQ(""); setFocus(false);
  };
  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") { e.preventDefault(); setSel((s) => Math.min(s + 1, hits.length)); }
    if (e.key === "ArrowUp") { e.preventDefault(); setSel((s) => Math.max(s - 1, 0)); }
    if (e.key === "Escape") { setFocus(false); e.currentTarget.blur(); }
  };
  return (
    <form className="omni" role="search" ref={box} onSubmit={(e) => { e.preventDefault(); if (q.trim()) run(sel); }}>
      <Icon name="search" size={15} />
      <input value={q} onChange={(e) => { setQ(e.target.value); setSel(0); setFocus(true); }} onFocus={() => { setFocus(true); load(); }}
        placeholder={t("Search, or ask a question…")} aria-label="Ask a question" role="combobox" aria-autocomplete="list" aria-controls="omni-pop"
        aria-expanded={focus && !!needle} onKeyDown={onKeyDown} />
      {focus && needle && <OmniPop q={q} hits={hits} sel={sel} setSel={setSel} run={run} />}
    </form>
  );
}
