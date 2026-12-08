"use client";
import dynamic from "next/dynamic";
import { useSearchParams } from "next/navigation";
import { createContext, Dispatch, ReactNode, SetStateAction, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api, setMoneyCurrency, store } from "./api";
import { Toasts } from "./overlays";
import type { ConfirmOpts, DialogState, PromptOpts, Toast, ToastTone } from "./overlays";
import { Appearance, applyAppearance, DEFAULT_APPEARANCE, effectiveColors, readAppearance, saveAppearance } from "./prefs";
import { applyPalette } from "./palettes";

export type { ConfirmOpts, PromptOpts, ToastTone };
export type Me = { id: string; name: string; email: string; theme: string; language: string; phone?: string; notify_channels?: string[];
  /** Set when this person may open the admin console (/admin/). */
  is_admin?: boolean; admin_read_only?: boolean;
  /** A read-only demo visitor ("Try the sample project, no sign-up"). */
  guest?: boolean };
export type Project = { id: string; name: string; is_demo: boolean; currency?: string; site_city?: string | null };
export type Agent = { code: string; name: string; mode: string; status: string; message?: string; last_run?: { summary: string } };
/** Public runtime configuration (GET /runtime-config): values are JSON of any shape, so read them through cfgText. */
export type RuntimeConfig = Record<string, unknown>;
/** A config value as text, or the fallback when it is missing or not a string. */
export const cfgText = (cfg: RuntimeConfig, key: string, fallback = ""): string => {
  const v = cfg[key];
  return typeof v === "string" && v ? v : fallback;
};
interface Announcement { text: string; tone?: string }
type Banner = { text: string; critical: boolean } | null;
const LOCALES: Record<string, string> = { ta: "ta-IN", hi: "hi-IN" };

const Drawer = dynamic(() => import("./dialogs").then((m) => m.Drawer), { ssr: false });
const Dialog = dynamic(() => import("./dialogs").then((m) => m.Dialog), { ssr: false });

type Ctx = {
  me: Me | null | undefined; setMe: (m: Me) => void; project: Project | null; projects: Project[]; selectProject: (id: string) => void;
  reloadProjects: () => Promise<void>; rc: RuntimeConfig; t: (k: string) => string; lang: string; setLang: (l: string) => Promise<void>;
  agents: Agent[]; refreshAgents: () => void; tick: number; toast: (m: string, tone?: ToastTone) => void; drawer: (title: string, body: ReactNode) => void;
  feature: (f: string) => boolean; locale: string;
  /** True while the side drawer (source viewer, record details) is open. */
  drawerOpen: boolean;
  /** In-app replacements for window.confirm / window.prompt: styled, keyboard friendly, translated. */
  confirm: (o: ConfirmOpts) => Promise<boolean>; promptText: (o: PromptOpts) => Promise<string | null>;
  appearance: Appearance; setAppearance: (a: Appearance) => void;
  /** Re-read the public site settings (after the console changes one), so every part of the app sees the new value. */
  reloadConfig: () => Promise<void>;
};
const C = createContext<Ctx>(null as unknown as Ctx);
/** The app context itself, so a part of a page can re-provide it with a local override (see DetailScope). */
export const AppContext = C;
export type AppCtx = Ctx;
export const useApp = () => useContext(C);

function applyTheme(cfg: RuntimeConfig, th?: string) {
  const d = cfgText(cfg, "ui.default_theme");
  // Light is the default: only an explicit "dark" (the person's own choice, else the admin default) turns dark. "system" means light.
  const pick = (v?: string) => (v === "light" || v === "dark" ? v : undefined);
  const theme = pick(th) ?? pick(d) ?? "light";
  document.documentElement.dataset.theme = theme;
}

function useToasts() {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const toast = useCallback((m: string, tone: ToastTone = "ok") => {
    const id = Date.now() + Math.random();
    setToasts((xs) => [...xs.slice(-2), { id, text: m, tone }]);
    setTimeout(() => setToasts((xs) => xs.filter((x) => x.id !== id)), tone === "bad" ? 6000 : 3500);
  }, []);
  const dismiss = useCallback((id: number) => setToasts((xs) => xs.filter((y) => y.id !== id)), []);
  return { toasts, toast, dismiss };
}

function useDialogs() {
  const [dlg, setDlg] = useState<DialogState>(null);
  /** Opening a dialog while another is open cancels the first, so no caller waits forever. */
  const openDlg = useCallback((next: NonNullable<DialogState>) => setDlg((cur) => { cur?.resolve(null); return next; }), []);
  const confirm = useCallback((o: ConfirmOpts) => new Promise<boolean>((res) => openDlg({ ...o, label: "", kind: "confirm", resolve: (v) => res(v !== null) })), [openDlg]);
  const promptText = useCallback((o: PromptOpts) => new Promise<string | null>((res) => openDlg({ ...o, kind: "prompt", resolve: res })), [openDlg]);
  return { dlg, setDlg, confirm, promptText };
}

function useLanguage() {
  const [dict, setDict] = useState<Record<string, string>>({});
  const [lang, setLangState] = useState("en");
  const t = useCallback((k: string) => dict[k] || k, [dict]);
  const setLang = useCallback(async (l: string) => {
    const lg = ["en", "ta", "hi"].includes(l) ? l : "en";
    setLangState(lg); document.documentElement.lang = lg;
    try { setDict(await api(`/i18n/${lg}`)); } catch { setDict({}); }
  }, []);
  const setLangDict = useCallback((l: string, d: Record<string, string>) => { setLangState(l); document.documentElement.lang = l; setDict(d); }, []);
  return { t, lang, setLang, setLangDict };
}

function useProjects() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [project, setProject] = useState<Project | null>(null);
  useEffect(() => { setMoneyCurrency(project?.currency); }, [project]);
  const reloadProjects = useCallback(async () => {
    const ps = await api<Project[]>("/projects");
    setProjects(ps);
    const saved = store.get("pd_project");
    setProject(ps.find((p) => p.id === saved) || ps[0] || null);
  }, []);
  const applyProjects = useCallback((ps: Project[]) => {
    setProjects(ps);
    const saved = store.get("pd_project");
    setProject(ps.find((p) => p.id === saved) || ps[0] || null);
  }, []);
  const selectProject = (id: string) => { store.set("pd_project", id); setProject(projects.find((p) => p.id === id) || null); };
  return { projects, project, reloadProjects, selectProject, applyProjects };
}

/** Agents list and the announcement banner for the current project; both reload when the project or config changes. */
function useProjectStatus(project: Project | null, rc: RuntimeConfig, initial: Announcement[]) {
  const [agents, setAgents] = useState<Agent[]>([]);
  const [banner, setBanner] = useState<Banner>(null);
  const projectId = project?.id;
  const refreshAgents = useCallback(() => {
    if (projectId) api<Agent[]>(`/agents?project_id=${projectId}`).then(setAgents).catch(() => {});
  }, [projectId]);
  useEffect(() => {
    let live = true;
    refreshAgents();
    const fetchAnn = projectId ? api<Announcement[]>(`/announcements/active?project_id=${projectId}`) : Promise.resolve(initial);
    fetchAnn.then((a) => {
      const msgs = [rc["maintenance.on"] ? rc["maintenance.message"] : null, rc["content.banner"], ...a.map((x) => x.text)].filter(Boolean);
      if (live) setBanner(msgs.length ? { text: msgs.join("  ·  "), critical: a.some((x) => x.tone === "critical") } : null);
    }).catch(() => { /* banner is optional */ });
    return () => { live = false; };
  }, [projectId, rc, refreshAgents, initial]);
  return { agents, banner, refreshAgents };
}

/** Fired just before signing out: open live connections close first. */
export const SIGN_OUT_EVENT = "pd:signout";

interface LiveArgs { project: Project | null; refreshAgents: () => void; setLang: (l: string) => Promise<void>; lang: string;
  setRc: (c: RuntimeConfig) => void; bumpTick: () => void }
/** Server-sent events: refresh data when runs finish, alerts arrive or an admin changes the config. */
function useLiveUpdates({ project, refreshAgents, setLang, lang, setRc, bumpTick }: LiveArgs) {
  const projectId = project?.id;
  useEffect(() => {
    if (!projectId) return;
    const src = new EventSource(`/api/v1/events/stream?project_id=${projectId}`);
    let tm: ReturnType<typeof setTimeout> | undefined;
    const bump = () => { clearTimeout(tm); tm = setTimeout(() => { bumpTick(); refreshAgents(); }, 600); };
    ["run.finished", "alert.created", "decision.created", "risk.updated", "bid.received"].forEach((e) => src.addEventListener(e, bump));
    src.addEventListener("config.changed", async () => { setRc(await api<RuntimeConfig>("/runtime-config")); await setLang(lang); bump(); });
    const stop = () => { clearTimeout(tm); src.close(); };
    window.addEventListener(SIGN_OUT_EVENT, stop);         // closed before the session ends, so it never retries signed out
    return () => { stop(); window.removeEventListener(SIGN_OUT_EVENT, stop); };
  }, [projectId, refreshAgents, setLang, lang, setRc, bumpTick]);
}

/** Colours: the site theme (console) or this person's own, re-applied whenever either changes. Site settings also
 *  reload when the tab comes back into view, so a console change reaches pages that have no live event stream open. */
function usePalette(rc: RuntimeConfig, appearance: Appearance, setRc: (c: RuntimeConfig) => void) {
  useEffect(() => {
    if (Object.keys(rc).length === 0) return;             // before /bootstrap: keep the remembered palette from BOOT_SCRIPT
    applyPalette(effectiveColors(rc, appearance));
  }, [rc, appearance]);
  useEffect(() => {
    const refresh = () => { if (document.visibilityState === "visible") api<RuntimeConfig>("/runtime-config").then(setRc).catch(() => { /* offline: keep current */ }); };
    document.addEventListener("visibilitychange", refresh);
    return () => document.removeEventListener("visibilitychange", refresh);
  }, [setRc]);
}

interface BootArgs { setRc: (c: RuntimeConfig) => void; setMe: Dispatch<SetStateAction<Me | null | undefined>>; setLangDict: (l: string, d: Record<string, string>) => void;
  setLang: (l: string) => Promise<void>; applyProjects: (ps: Project[]) => void; setAppearance: (a: Appearance) => void;
  setAnnouncements: (a: Announcement[]) => void }
type Session = { signed_in: boolean; user: Me | null };
/** GET /bootstrap payload: everything the first paint needs, in one round trip. */
interface Bootstrap { runtime_config: RuntimeConfig; session: Session; i18n: Record<string, string>; projects: Project[]; announcements: Announcement[] }
const LANG_CODES = ["en", "ta", "hi"];
const wantedLang = () => { const l = store.get("pd_lang") || (navigator.language || "en").slice(0, 2); return LANG_CODES.includes(l) ? l : "en"; };

/** First load: ONE request (config, session, strings, projects, announcements). Signed-in frame appears once the projects
 *  are known, so the first paint is the real home page. If the account language differs from the guess, only strings reload. */
function useBootstrap(args: BootArgs) {
  const boot = useRef(args);
  useEffect(() => {
    const a = readAppearance(); applyAppearance(a);
    const b = boot.current;
    (async () => {
      b.setAppearance(a);
      let data: Bootstrap | null = null;
      try { data = await api<Bootstrap>(`/bootstrap?lang=${wantedLang()}`); } catch { /* offline or old server: show the sign-in page */ }
      const cfg = data?.runtime_config ?? {};
      if (data) { b.setRc(cfg); b.setAnnouncements(data.announcements || []); }
      const user = data?.session?.user ?? null;
      if (data && user) {
        b.setLangDict(wantedLang(), data.i18n); b.applyProjects(data.projects); applyTheme(cfg, user.theme); b.setMe(user);
        if (user.language !== wantedLang()) void b.setLang(user.language);
        return;
      }
      b.setMe(null); if (data) b.setLangDict(wantedLang(), data.i18n); applyTheme(cfg);
    })();
  }, []);
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [rc, setRc] = useState<RuntimeConfig>({});
  const [tick, setTick] = useState(0);
  const [appearance, setAppearanceState] = useState<Appearance>(DEFAULT_APPEARANCE);
  const [dr, setDr] = useState<{ title: string; body: ReactNode } | null>(null);
  const { toasts, toast, dismiss } = useToasts();
  const { dlg, setDlg, confirm, promptText } = useDialogs();
  const { t, lang, setLang, setLangDict } = useLanguage();
  const { projects, project, reloadProjects, selectProject, applyProjects } = useProjects();
  const [boot0, setBoot0] = useState<Announcement[]>([]);
  const { agents, banner, refreshAgents } = useProjectStatus(project, rc, boot0);
  const drawer = useCallback((title: string, body: ReactNode) => setDr({ title, body }), []);
  const feature = useCallback((f: string) => rc[`features.${f}`] !== false, [rc]);
  const bumpTick = useCallback(() => setTick((x) => x + 1), []);
  useBootstrap({ setRc, setMe, setLangDict, setLang, applyProjects, setAppearance: setAppearanceState, setAnnouncements: setBoot0 });
  useLiveUpdates({ project, refreshAgents, setLang, lang, setRc, bumpTick });
  usePalette(rc, appearance, setRc);

  const value: Ctx = {
    me, setMe: (m) => { setMe(m); applyTheme(rc, m.theme); }, project, projects, selectProject, reloadProjects, rc, t, lang, setLang,
    agents, refreshAgents, tick, toast, feature, locale: LOCALES[lang] || "en-IN", confirm, promptText,
    drawer, drawerOpen: !!dr, appearance,
    setAppearance: (a) => { saveAppearance(a); setAppearanceState(a); },
    reloadConfig: async () => { setRc(await api<RuntimeConfig>("/runtime-config")); },
  };
  return (
    <C.Provider value={value}>
      {banner && <div className={`banner ${banner.critical ? "bad" : ""}`} role={banner.critical ? "alert" : "status"}>{banner.text}</div>}
      {children}
      {dr && <Drawer title={dr.title} onClose={() => setDr(null)}>{dr.body}</Drawer>}
      {dlg && <Dialog d={dlg} t={t} onDone={(v) => { dlg.resolve(v); setDlg(null); }} />}
      <Toasts toasts={toasts} onDismiss={dismiss} />
    </C.Provider>
  );
}

/** Query parameter that follows client-side navigation (callers sit under <Suspense> for static export). */
export function useQuery(name: string): string | null {
  return useSearchParams().get(name);
}

export function useLoad<T>(fn: () => Promise<T>, deps: unknown[]): [T | undefined, unknown, () => void] {
  const [data, setData] = useState<T>();
  const [err, setErr] = useState<unknown>();
  const [n, setN] = useState(0);
  useEffect(() => { let live = true; fn().then((d) => { if (live) { setData(d); setErr(undefined);
    } }).catch((e) => live && setErr(e)); return () => { live = false; }; // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, n]);
  return [data, err, () => setN((x) => x + 1)];
}
