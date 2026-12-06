"use client";
import { useEffect } from "react";
import { useApp } from "@/lib/app";
import { useAssistant } from "./assistant";
import { ASK_SAMPLES } from "./assistant-rules";
import { Icon } from "./icons";

/** /ask/ (old link): opens the assistant and explains where it lives. */
export function AskHome() {
  const { t } = useApp();
  const a = useAssistant();
  useEffect(() => { a.show(); }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <section className="card ask-home">
      <span className="ptile accent lg"><Icon name="sparkles" size={22} /></span>
      <div>
        <h1>{t("Ask about your project")}</h1>
        <p className="muted">{t("The assistant is now on every page. Open it with the AI button at the bottom right of every page. It knows which page you are on and keeps your past conversations.")}</p>
        <ul className="as-promise">
          <li><Icon name="link" size={14} />{t("Every answer shows where it came from: document, page and line.")}</li>
          <li><Icon name="help" size={14} />{t("If the answer is not in your documents, it says so instead of guessing.")}</li>
          <li><Icon name="lock" size={14} />{t("It can read and explain, but never changes anything.")}</li>
        </ul>
        <div className="row u-mt-14">{ASK_SAMPLES.map((q) => <button key={q} className="ghost sm" onClick={() => a.ask(t(q))}>{t(q)}</button>)}</div>
      </div>
    </section>);
}
