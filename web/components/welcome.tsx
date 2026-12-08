"use client";
/** Public landing, sign-in / create-account, and the first-run screen for someone with no project yet. */
import { useRouter } from "next/navigation";
import { FormEvent, useEffect, useRef, useState } from "react";
import { api, errorText, store } from "@/lib/api";
import { cfgText, Me, useApp } from "@/lib/app";
import { Icon, IconName } from "./icons";
import { PageHead } from "./ui";
import { DemoChoice } from "./demo";
import { Landing, AuthIntent } from "./landing";
import { BrandLogo, BRAND } from "./x";
import { MiniHub } from "./landing-visual";
import { modeKey } from "@/lib/prefs";
import type { DemoLoad } from "@/lib/types";

const DEFAULT_MIN_PASSWORD = 8;
const EXAMPLE_EMAIL = "priya.sharma@yourcompany.com";
const EXAMPLE_PASSWORD = "Quvi@2026";
/** The server's real password rule (AUTH_MIN_PASSWORD_LENGTH), sent in the public runtime config. */
function useMinPassword(): number {
  const { rc } = useApp();
  const n = Number(rc["auth.min_password_length"]);
  return Number.isFinite(n) && n > 0 ? n : DEFAULT_MIN_PASSWORD;
}
type LoginOut = Me & { created?: boolean };

type Mode = "signin" | "signup";
type View = Mode | "forgot";
interface AuthProps { intent: AuthIntent; back: () => void }
const NAME_MAX = 80;
const CODE_LEN = 6;

/** After any successful sign-in: save the language for a new account, open the sample if asked, load projects. */
function useFinishSignIn(intent: AuthIntent) {
  const { lang, setLang, setMe, reloadProjects } = useApp();
  return async (out: LoginOut) => {
    let me: Me = out;
    if (out.created && out.language !== lang) {      // best effort: a failed language save must not mask a successful sign-in
      try { me = await api<Me>("/me", { method: "PATCH", body: { language: lang } }); } catch { /* keep the signed-in account as is */ }
    }
    if (intent === "demo") await loadSampleFor();
    setMe(me); await setLang(me.language); await reloadProjects();
  };
}

/** Sign in (the account must exist) or create an account (the email must be new); the name is optional. */
function useAuthSubmit(intent: AuthIntent) {
  const { t } = useApp();
  const finish = useFinishSignIn(intent);
  const minPw = useMinPassword();
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent<HTMLFormElement>, mode: Mode) => {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    const email = String(f.get("email") || "").trim();
    const password = String(f.get("password") || "");
    const name = String(f.get("name") || "").trim();
    if (!email || !password) { setErr(t("Enter your email and password to continue.")); return; }
    if (mode === "signup" && password.length < minPw) { setErr(`${t("Use at least")} ${minPw} ${t("characters.")}`); return; }
    setBusy(true); setErr("");
    try {
      const body = mode === "signup" && name ? { email, password, name, mode } : { email, password, mode };
      await finish(await api<LoginOut>("/auth/login", { method: "POST", body }));
    } catch (er) { setErr(errorText(er)); setBusy(false); }
  };
  return { err, busy, submit };
}

/** The instant recorded copy of the sample project, chosen as the current project; a failure leaves the empty first-run page. */
async function loadSampleFor(): Promise<void> {
  try {
    const r = await api<DemoLoad>("/demo/load?mode=recorded", { method: "POST" });
    store.set("pd_project", r.project_id); store.set(modeKey(r.project_id), r.llm_mode);
  } catch { /* the first-run page offers the sample again */ }
}

interface PwProps { id?: string; name?: string; label: string; autoComplete: string; show: boolean; setShow: (v: boolean) => void }

function PasswordField({ id = "login-password", name = "password", label, autoComplete, show, setShow }: PwProps) {
  const { t } = useApp();
  return (
    <>
      <label htmlFor={id}>{label}</label>
      <span className="login-pw">
        <input id={id} name={name} type={show ? "text" : "password"} required autoComplete={autoComplete} aria-describedby="login-help" placeholder={autoComplete === "new-password" ? EXAMPLE_PASSWORD : ""} />
        <button type="button" className="icon login-eye" aria-label={t(show ? "Hide password" : "Show password")} aria-pressed={show}
          onClick={() => setShow(!show)}><Icon name={show ? "eyeOff" : "eye"} size={18} /></button>
      </span>
    </>
  );
}

function AuthTabs({ mode, setMode }: { mode: Mode; setMode: (m: Mode) => void }) {
  const { t } = useApp();
  return (
    <div className="login-tabs" role="tablist" aria-label={t("Account")}>
      {(["signin", "signup"] as const).map((m) => (
        <button key={m} type="button" role="tab" id={`tab-${m}`} aria-selected={mode === m} aria-controls="auth-panel" tabIndex={mode === m ? 0 : -1}
          className={mode === m ? "on" : ""} onClick={() => setMode(m)}>{t(m === "signin" ? "Sign in" : "Create account")}</button>))}
    </div>
  );
}

const VALUES: { icon: IconName; text: string }[] = [
  { icon: "scale", text: "Compare every bid on the same footing" },
  { icon: "clock", text: "See delivery risks before you order" },
  { icon: "link", text: "Every number linked to its source" },
];

/** The colourful left half of the sign-in screen: logo, promise, three short value lines and the animated agent hub. */
function BrandPanel() {
  const { t } = useApp();
  return (
    <div className="login-side">
      <div className="login-glow" aria-hidden="true"><span /><span /></div>
      <span className="login-logo"><BrandLogo kind="wordmark" /></span>
      <p className="login-promise">{t(BRAND.promise)}</p>
      <ul className="login-values">{VALUES.map((v, i) => (
        <li key={v.text} style={{ animationDelay: `${0.15 + i * 0.12}s` }}><span className="login-vic"><Icon name={v.icon} size={16} /></span>{t(v.text)}</li>))}</ul>
      <MiniHub />
      <p className="login-side-foot">{t("Nine specialist agents. One clear answer.")}</p>
    </div>);
}

function Brand({ back }: { back: () => void }) {
  const { t } = useApp();
  return (
    <div className="login-brand"><BrandLogo kind="full" />
      <button type="button" className="link small login-back" onClick={back}>{t("Back to home")}</button></div>);
}

/** Forgot password: 1) email → a 6-digit code is emailed; 2) code + new password → signed in. */
function ForgotForm({ intent, done }: { intent: AuthIntent; done: () => void }) {
  const { t } = useApp();
  const finish = useFinishSignIn(intent);
  const minPw = useMinPassword();
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const [show, setShow] = useState(false);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (fn: () => Promise<void>) => { setBusy(true); setMsg(""); try { await fn(); } catch (er) { setMsg(errorText(er)); } finally { setBusy(false); } };
  const send = (e: FormEvent<HTMLFormElement>) => { e.preventDefault();
    if (!email.trim()) { setMsg(t("Enter the email you signed up with.")); return; }
    run(async () => { await api("/auth/forgot-password", { method: "POST", body: { email: email.trim() } }); setSent(true); }); };
  const reset = (e: FormEvent<HTMLFormElement>) => { e.preventDefault();
    const f = new FormData(e.currentTarget); const code = String(f.get("code") || "").trim(); const pw = String(f.get("new_password") || "");
    if (code.length !== CODE_LEN) { setMsg(t("Enter the 6-digit code from the email.")); return; }
    if (pw.length < minPw) { setMsg(`${t("Use at least")} ${minPw} ${t("characters.")}`); return; }
    run(async () => finish(await api<LoginOut>("/auth/reset-password", { method: "POST", body: { email: email.trim(), code, new_password: pw } }))); };
  return (
    <form className="login-fields" id="forgot" onSubmit={sent ? reset : send} noValidate>
      <h1>{t("Reset your password")}</h1>
      <p className="muted login-help" id="login-help">{t(sent ? "If an account uses this email, we sent it a 6-digit code. It is valid for 10 minutes."
        : "Enter your email and we will send you a 6-digit code.")}</p>
      <label>{t("Your email")}<input name="email" type="email" required autoComplete="email" inputMode="email" autoFocus={!sent} readOnly={sent}
        value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" /></label>
      {sent && <><label>{t("6-digit code")}<input name="code" inputMode="numeric" autoComplete="one-time-code" maxLength={CODE_LEN} pattern="[0-9]{6}" autoFocus required /></label>
        <PasswordField id="reset-password" name="new_password" label={t("New password or PIN")} autoComplete="new-password" show={show} setShow={setShow} /></>}
      <div className="err" id="forgot-err" role="alert">{msg}</div>
      <button className="login-go" disabled={busy}>{busy ? t("Please wait…") : t(sent ? "Set new password and sign in" : "Send code")}</button>
      <div className="login-links">
        {sent && <button type="button" className="link small" disabled={busy} onClick={() => run(async () => { await api("/auth/forgot-password", { method: "POST", body: { email: email.trim() } }); setMsg(t("A new code was sent.")); })}>{t("Send a new code")}</button>}
        <button type="button" className="link small" onClick={done}>{t("Back to sign in")}</button></div>
    </form>);
}

interface FieldsProps { mode: Mode; intent: AuthIntent; err: string; busy: boolean; forgot: () => void }

function AuthFields({ mode, intent, err, busy, forgot }: FieldsProps) {
  const { t } = useApp();
  const minPw = useMinPassword();
  const [show, setShow] = useState(false);
  return (
    <div id="auth-panel" role="tabpanel" aria-labelledby={`tab-${mode}`} className="login-fields">
      <h1>{t(mode === "signin" ? "Welcome back" : "Create your account")}</h1>
      <p className="muted login-help" id="login-help">{t(mode === "signup"
        ? (intent === "demo" ? "Create your account and we open a ready-to-explore project for you." : "Your work email, your name (optional) and a password.")
        : "Sign in with the email and password you signed up with.")}</p>
      <TrustNote />
      <label>{t("Your email")}<input name="email" type="email" required autoComplete="email" inputMode="email" autoFocus placeholder={EXAMPLE_EMAIL} aria-describedby="login-help" /></label>
      {mode === "signup" && <label>{t("Your name (optional)")}<input name="name" type="text" autoComplete="name" maxLength={NAME_MAX} /></label>}
      <PasswordField label={t("Password")} autoComplete={mode === "signup" ? "new-password" : "current-password"} show={show} setShow={setShow} />
      {mode === "signup" && <p className="small muted login-hint" id="pw-hint">{t("At least")} {minPw} {t("characters. Mix letters, numbers and a symbol, e.g.")} <code>{EXAMPLE_PASSWORD}</code></p>}
      {mode === "signin" && <div className="login-links"><button type="button" className="link small" id="forgot-link" onClick={forgot}>{t("Forgot password?")}</button></div>}
      <div className="err" id="start-err" role="alert">{err}</div>
      <button className="login-go" disabled={busy}>{busy ? t("Please wait…") : t(mode === "signin" ? "Sign in" : "Create account")} {!busy && <Icon name="arrowRight" size={16} />}</button>
      <ExampleNote minPw={minPw} />
    </div>);
}

/** Why we ask for an account: security only. Any address works, so evaluators can look through everything. */
function TrustNote() {
  const { t } = useApp();
  return (
    <div className="login-trust" role="note">
      <Icon name="shield" size={16} />
      <div>
        <b>{t("Sign-in is for security and validation only")}</b>
        <span>{t("It keeps each workspace private and protects the service from misuse. No confirmation email is sent, so you may use any email address and password, including a placeholder, to explore the complete product.")}</span>
      </div>
    </div>);
}

/** A worked example of what to type, so the form is clear at a glance. Example only: not a real account. */
function ExampleNote({ minPw }: { minPw: number }) {
  const { t } = useApp();
  return (
    <div className="login-example" role="note">
      <b>{t("Example")}</b>
      <span>{t("Email")}: <code>{EXAMPLE_EMAIL}</code></span>
      <span>{t("Password")}: <code>{EXAMPLE_PASSWORD}</code> <span className="muted">({t("at least")} {minPw} {t("characters")})</span></span>
      <span className="muted">{t("Any email address works; it is not verified. Sign up once to explore every part of QUVI.")}</span>
    </div>);
}

/** The account card: Sign in, Create account, or Forgot password. */
export function AuthCard({ intent, back }: AuthProps) {
  const { t, lang, setLang, rc } = useApp();
  const [view, setView] = useState<View>(intent === "signin" ? "signin" : "signup");
  const { err, busy, submit } = useAuthSubmit(intent);
  const product = t(cfgText(rc, "content.product_name", "QUVI"));
  const title = view === "signin" ? "Sign in" : view === "signup" ? "Create account" : "Reset your password";
  useEffect(() => { document.title = `${t(title)} · ${product}`; }, [t, product, title]);
  return (
    <main className="login-wrap" id="main">
      <div className="login-shell">
        <BrandPanel />
        <div className="login-card">
          <Brand back={back} />
          {view === "forgot" ? <ForgotForm intent={intent} done={() => setView("signin")} /> : <form id="start" className="login-form" onSubmit={(e) => submit(e, view)} noValidate>
            <AuthTabs mode={view} setMode={setView} />
            <AuthFields mode={view} intent={intent} err={err} busy={busy} forgot={() => setView("forgot")} />
          </form>}
          <label className="login-lang">{t("Language")}<select id="lang-pick" value={lang} aria-label={t("Choose a language")}
            onChange={(e) => { store.set("pd_lang", e.target.value); setLang(e.target.value); }}>
            <option value="en">English</option><option value="ta">தமிழ்</option><option value="hi">हिन्दी</option></select></label>
          <p className="small muted login-foot"><a href="/privacy">{t("Privacy notice")}</a></p>
        </div>
      </div>
    </main>
  );
}

/** What a signed-out visitor sees: the landing page, then the account card once they choose to sign in or try the demo. */
type GuestOut = Me & { project_id: string };

/** "Try the sample project": a read-only guest session on the preloaded sample, no sign-up. On failure, offer sign-up. */
function GuestStart({ fallback, back }: { fallback: () => void; back: () => void }) {
  const { t, setMe, reloadProjects } = useApp();
  const [err, setErr] = useState("");
  const started = useRef(false);                 // one guest per click, even if the effect runs twice
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    (async () => {
      try {
        const out = await api<GuestOut>("/auth/guest", { method: "POST" });
        store.set("pd_project", out.project_id); store.set(modeKey(out.project_id), "recorded");
        setMe(out); await reloadProjects();
      } catch (er) { setErr(errorText(er)); }
    })();
  }, [setMe, reloadProjects]);
  return (
    <div className="login-wrap"><div className="login-card" role="status" aria-live="polite">
      {err ? <>
        <p className="error">{err}</p>
        <div className="row gap"><button type="button" onClick={fallback}>{t("Create an account instead")}</button>
          <button type="button" className="ghost" onClick={back}>{t("Back")}</button></div>
      </> : <p>{t("Opening the sample project…")}</p>}
    </div></div>);
}

export function Welcome() {
  const [intent, setIntent] = useState<AuthIntent | null>(null);
  const { t, rc } = useApp();
  useEffect(() => { if (!intent) document.title = t(cfgText(rc, "content.product_name", "QUVI")); }, [intent, t, rc]);
  if (intent === "demo") return <GuestStart fallback={() => setIntent("signup")} back={() => setIntent(null)} />;
  if (intent) return <AuthCard intent={intent} back={() => setIntent(null)} />;
  return <Landing go={setIntent} />;
}

/** First-run and "start something new": the sample project, a live build of it, or your own project. Also shown at /new/. */
export function StartChoices() {
  const { t, feature } = useApp();
  const router = useRouter();
  return (
    <div className="start-grid">
      {feature("demo_project") && <DemoChoice />}
      <button className="start-card" id="start-own" onClick={() => router.push("/new/")}>
        <span className="ptile violet"><Icon name="folder" size={22} /></span>
        <b>{t("Start your own project")}</b>
        <span className="small">{t("Upload your specifications, schedule and procurement log. We set up packages and equipment for you.")}</span>
        <span className="go">{t("Set up")}<Icon name="arrowRight" size={14} /></span></button>
    </div>);
}

export function NoProject() {
  const { t, me } = useApp();
  return (
    <>
      <PageHead icon="sparkles" title={`${t("Welcome")}${me?.name ? `, ${me.name.split(" ")[0]}` : ""}`}
        sub={t("Pick how you want to begin. You can switch projects or start another one any time from the project menu at the top.")} />
      <StartChoices />
    </>
  );
}
