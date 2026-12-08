"use client";
/** Console AI > AI interactions: what people asked the assistant, who asked, in which project, and how it was answered. */
import { useCallback, useState } from "react";
import { ShareBars } from "./charts";
import { Card, Chip, PageHead, Tone } from "./common";
import { Tile } from "./overview";
import { Col, PageOf, Pick, SearchBox, ServerList, useServerPage, when } from "./paged";

interface Question { id: string; at: string; user: string; project: string | null; question: string; outcome: string; confidence: number | null }
interface QuestionsPage extends PageOf<Question> {
  summary: { questions: number; people: number; outcomes: Record<"verified" | "partial" | "abstained" | "refused", number> };
}

const OUTCOME: Record<string, [string, Tone]> = { verified: ["Verified", "ok"], partial: ["Partly verified", "warn"], abstained: ["Not enough in the documents", "grey"], refused: ["Refused", "bad"] };
const RANGES: [string, string][] = [["7", "Last 7 days"], ["30", "Last 30 days"], ["90", "Last 90 days"], ["365", "Last year"]];

const COLS: Col<Question>[] = [
  ["When", (r) => <span className="small">{when(r.at)}</span>],
  ["Who", (r) => r.user],
  ["Project", (r) => <span className="small">{r.project || "—"}</span>],
  ["Question", (r) => <span className="adm-question">{r.question}</span>],
  ["Answer", (r) => { const [w, tone] = OUTCOME[r.outcome] || [r.outcome, "grey"]; return <Chip tone={tone}>{w}</Chip>; }],
  ["Confidence", (r) => (r.confidence == null ? "—" : `${Math.round(r.confidence * 100)}%`), "num"],
];

export function AiInteractions() {
  const [q, setQ] = useState("");
  const [days, setDays] = useState("30");
  const onSearch = useCallback((v: string) => setQ(v), []);
  const { data, err, pager } = useServerPage<QuestionsPage>("/ai/questions", { q, days });
  const s = data?.summary;
  return (<><PageHead title="AI interactions" sub="Every question people asked the assistant, and whether the answer was verified against the documents." />
    {s && <div className="adm-tiles">
      <Tile label="Questions" value={s.questions} sub={`${s.people} people asked`} color="var(--c-violet)" />
      <Tile label="Verified" value={s.outcomes.verified} sub="every claim matched a source" color="var(--ok)" />
      <Tile label="Partly verified" value={s.outcomes.partial} sub="some claims removed" color="var(--c-amber)" />
      <Tile label="Refused" value={s.outcomes.refused} sub="unsafe or an action" color="var(--c-rose)" /></div>}
    {s && <Card title="How questions were answered"><ShareBars empty="No questions in this period." parts={[
      { label: "Verified", value: s.outcomes.verified, color: "var(--ok)" }, { label: "Partly verified", value: s.outcomes.partial, color: "var(--c-amber)" },
      { label: "Not enough in the documents", value: s.outcomes.abstained, color: "var(--c-sky)" }, { label: "Refused", value: s.outcomes.refused, color: "var(--c-rose)" }]} /></Card>}
    <Card title="Questions"><div className="admin-filters"><SearchBox onSearch={onSearch} placeholder="Search questions or people" />
      <Pick label="Period" value={days} options={RANGES} onChange={setDays} /></div>
      <ServerList data={data} err={err} cols={COLS} rowKey={(r) => r.id} empty="No questions match." pager={pager} /></Card></>);
}
