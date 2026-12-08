"use client";
/** Read-only demo lock for guests ("Try the sample project, no sign-up").
 *  - Pages: buttons that would change something (upload, edit, compare, award, ...) are hidden; any other action opens
 *    a Stop notice.
 *  - Assistant: shown exactly as for signed-in users. Only chatting is locked: hovering, focusing or clicking the chat
 *    box (or anything that would send a message) shows a small "sign in to unlock" pop-up instead.
 *  The server refuses every non-read request from a guest as well, so this is the friendly layer, not the guard. */
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { useApp } from "@/lib/app";

const ACTION_WORDS = /\b(upload|edit|change|compare|award|approve|reject|accept|send|submit|save|delete|remove|add|invite|import|re-?run|run|retry|connect|create|new|replace|assign|mark|confirm|draft|request|resolve|dismiss|archive|restore|attach|browse|choose|start|generate|apply|reset|clear|use this|level|check now|refresh)\b/i;
/** Buttons that only show, hide or move between views stay allowed. */
const VIEW_WORDS = /^\s*(close|back|next|previous|prev|more|less|show|hide|expand|collapse|open|view|details|zoom|page|tour|menu|help|done|ok|cancel)\b/i;
/** Places where clicks only move around the app (menus, sidebar, tabs, expanders) and stay allowed. */
const NAVIGATION = [".side", ".nav", ".navdrawer", ".pswitch", ".menu", "#guest-banner", "#guest-stop", "#guest-hint",
  "[role='tab']", "[role='tablist']", "[aria-expanded]", "[aria-pressed]", "[data-guest-ok]", "summary", ".topbar .icon",
  ".skip", ".x-tabs", ".sw-tabs", ".seg", ".chip"].join(", ");
/** The assistant panel and the ask box in the top bar: visible as usual, only chatting is locked. */
const ASSISTANT = ".assistant, .omni";
const CHAT_BOX = ".as-compose2, .omni";
const INTERACTIVE = "button, [role='button'], input, textarea, label, a[download], [contenteditable='true']";
const TEXT_INPUTS = "textarea, input:not([type]), input[type='text'], input[type='search'], input[type='number'], input[type='email'], input[type='url']";
const HIDDEN_ATTR = "data-guest-hidden";
const HINT_W = 300;
const HINT_GAP = 10;
const HIDE_DELAY_MS = 350;
const CSS = `[${HIDDEN_ATTR}]{display:none!important}
#guest-stop{position:fixed;inset:0;z-index:10000;display:grid;place-items:center;background:rgba(15,23,42,.45)}
#guest-stop .gs-card{background:#fff;color:#0f172a;border-radius:16px;padding:28px 28px 22px;max-width:420px;width:calc(100% - 32px);text-align:center;box-shadow:0 20px 50px rgba(0,0,0,.25)}
#guest-stop .gs-sign{width:84px;height:84px;margin:0 auto 14px;display:grid;place-items:center;background:#dc2626;color:#fff;font:800 18px/1 system-ui;letter-spacing:.06em;clip-path:polygon(30% 0,70% 0,100% 30%,100% 70%,70% 100%,30% 100%,0 70%,0 30%)}
#guest-stop h2{margin:0 0 8px;font-size:20px}#guest-stop p{margin:0 0 18px;color:#334155;line-height:1.5}
#guest-stop .gs-row{display:flex;gap:10px;justify-content:center;flex-wrap:wrap}
#guest-hint{position:fixed;z-index:10001;width:${HINT_W}px;background:#0f172a;color:#fff;border-radius:12px;padding:12px 14px;font-size:13px;line-height:1.45;box-shadow:0 12px 30px rgba(0,0,0,.25)}
#guest-hint b{display:block;margin-bottom:4px;font-size:13.5px}
#guest-hint button{margin-top:8px;background:#fff;color:#0f172a;border:0;border-radius:8px;padding:6px 10px;font-weight:600;font-size:12.5px;cursor:pointer}
.as-compose2 textarea[readonly],.omni input[readonly]{cursor:not-allowed}`;

interface HintPos { left: number; top: number }

function label(el: Element): string {
  return `${el.textContent || ""} ${el.getAttribute("aria-label") || ""} ${el.getAttribute("title") || ""}`.trim();
}

function isNavigation(el: Element): boolean {
  if (el.closest(NAVIGATION)) return true;
  if (el.tagName === "A") return !el.hasAttribute("download");
  const text = label(el);
  return VIEW_WORDS.test(text) && !ACTION_WORDS.test(text);
}

/** Hide page action buttons and file pickers; make text boxes read-only. The assistant keeps every button. */
function lockPage(root: ParentNode): void {
  root.querySelectorAll("button, [role='button'], label, a[download]").forEach((el) => {
    if (el.hasAttribute(HIDDEN_ATTR) || el.closest(ASSISTANT) || isNavigation(el)) return;
    if (ACTION_WORDS.test(label(el))) el.setAttribute(HIDDEN_ATTR, "");
  });
  root.querySelectorAll("input[type='file']").forEach((el) => {
    (el.closest("label, .dropzone, .drop") || el).setAttribute(HIDDEN_ATTR, "");
  });
  root.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>(TEXT_INPUTS).forEach((el) => {
    if (el.readOnly || (el.closest(NAVIGATION) && !el.closest(ASSISTANT))) return;
    el.readOnly = true;
    if (el.closest(CHAT_BOX)) el.placeholder = "Sign in to chat with the assistant";
  });
}

function blocks(target: EventTarget | null): boolean {
  const el = target instanceof Element ? target.closest(INTERACTIVE) : null;
  if (!el || isNavigation(el)) return false;
  if (el.tagName === "LABEL") {                      // a label only matters when it toggles a box or opens a file picker
    const control = (el as HTMLLabelElement).control;
    return !!control && ["checkbox", "radio", "file"].includes((control as HTMLInputElement).type);
  }
  return true;
}

/** Inside the assistant only true view controls (tabs, expanders, close/back) stay free; anything else would chat. */
function assistantBlocks(target: EventTarget | null): boolean {
  const el = target instanceof Element ? target.closest(INTERACTIVE) : null;
  if (!el || !el.closest(ASSISTANT)) return false;
  if (el.closest("[role='tab'], [role='tablist'], [aria-expanded], [aria-pressed]") || el.tagName === "A") return false;
  const text = label(el);
  return !(VIEW_WORDS.test(text) && !ACTION_WORDS.test(text));
}

function hintPosition(anchor: Element): HintPos {
  const r = anchor.getBoundingClientRect();
  const left = Math.min(Math.max(HINT_GAP, r.left + r.width / 2 - HINT_W / 2), window.innerWidth - HINT_W - HINT_GAP);
  const above = r.top > 140;                         // room above the chat box: show it there, else below
  return { left, top: above ? r.top - HINT_GAP - 96 : r.bottom + HINT_GAP };
}

async function goToSignIn(): Promise<void> {
  await api("/auth/logout", { method: "POST" }).catch(() => undefined);
  location.href = "/"; // eslint-disable-line @next/next/no-location-assign-relative-destination -- full reload back to the landing page
}

interface HintProps { pos: HintPos; keep: () => void; leave: () => void }

function SignInHint({ pos, keep, leave }: HintProps) {
  const { t } = useApp();
  return (
    <div id="guest-hint" role="tooltip" style={{ left: pos.left, top: pos.top }} onMouseEnter={keep} onMouseLeave={leave}>
      <b>{t("Unlock the assistant")}</b>
      {t("Please sign in or create a free account to chat with the assistant and unlock the full view of QUVI.")}
      <br /><button type="button" onClick={goToSignIn}>{t("Sign in or create account")}</button>
    </div>);
}

function StopNotice({ close }: { close: () => void }) {
  const { t } = useApp();
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [close]);
  return (
    <div id="guest-stop" role="alertdialog" aria-modal="true" aria-labelledby="gs-title" onClick={(e) => { if (e.target === e.currentTarget) close(); }}>
      <div className="gs-card">
        <div className="gs-sign" aria-hidden="true">STOP</div>
        <h2 id="gs-title">{t("This is a read-only demo")}</h2>
        <p>{t("You can explore everything in the sample project, but you cannot upload, edit, compare or change anything here. Sign in or create a free account to unlock the full product.")}</p>
        <div className="gs-row">
          <button type="button" autoFocus onClick={close}>{t("OK, keep exploring")}</button>
          <button type="button" className="ghost" onClick={goToSignIn}>{t("Sign in or create account")}</button>
        </div>
      </div>
    </div>);
}

/** The small pop-up near the chat box: shown on hover, focus or click, hidden shortly after the pointer leaves. */
function useHint() {
  const [hint, setHint] = useState<HintPos | null>(null);
  const timer = useRef(0);
  const keep = useCallback(() => window.clearTimeout(timer.current), []);
  const leave = useCallback(() => { keep(); timer.current = window.setTimeout(() => setHint(null), HIDE_DELAY_MS); }, [keep]);
  const show = useCallback((anchor: Element) => { keep(); setHint(hintPosition(anchor)); }, [keep]);
  return { hint, show, keep, leave };
}

export function GuestLock() {
  const [stopped, setStopped] = useState(false);
  const close = useCallback(() => setStopped(false), []);
  const { hint, show, keep, leave } = useHint();
  useEffect(() => {
    let frame = 0;
    const relock = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(() => lockPage(document)); };
    relock();
    const observer = new MutationObserver(relock);
    observer.observe(document.body, { childList: true, subtree: true });
    const chatOf = (t: EventTarget | null) => (t instanceof Element ? t.closest(CHAT_BOX) : null);
    const refuse = (e: Event, target: EventTarget | null) => {
      e.preventDefault(); e.stopPropagation();
      const inAssistant = target instanceof Element ? target.closest(ASSISTANT) : null;
      if (inAssistant) show(chatOf(target) || (target as Element)); else setStopped(true);
    };
    const onClick = (e: MouseEvent) => { if (chatOf(e.target) || assistantBlocks(e.target) || blocks(e.target)) refuse(e, e.target); };
    const onOver = (e: MouseEvent) => { const chat = chatOf(e.target); if (chat) show(chat); };
    const onOut = (e: MouseEvent) => { if (chatOf(e.target) && !chatOf(e.relatedTarget)) leave(); };
    const onFocus = (e: FocusEvent) => { const chat = chatOf(e.target); if (chat) show(chat); };
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Enter" && e.key !== " ") return;
      const el = e.target instanceof Element ? e.target : null;
      if (el && (blocks(el) || el.matches(TEXT_INPUTS))) refuse(e, el);
    };
    const onSubmit = (e: Event) => refuse(e, e.target);
    const onDrop = (e: DragEvent) => { e.preventDefault(); if (e.type === "drop") setStopped(true); };
    const listeners: [string, EventListener][] = [["click", onClick as EventListener], ["mouseover", onOver as EventListener],
      ["mouseout", onOut as EventListener], ["focusin", onFocus as EventListener], ["keydown", onKey as EventListener],
      ["submit", onSubmit], ["dragover", onDrop as EventListener], ["drop", onDrop as EventListener]];
    listeners.forEach(([name, fn]) => document.addEventListener(name, fn, true));
    return () => {
      observer.disconnect(); cancelAnimationFrame(frame);
      listeners.forEach(([name, fn]) => document.removeEventListener(name, fn, true));
    };
  }, [show, leave]);
  return (
    <>
      <style>{CSS}</style>
      {hint && <SignInHint pos={hint} keep={keep} leave={leave} />}
      {stopped && <StopNotice close={close} />}
    </>);
}
