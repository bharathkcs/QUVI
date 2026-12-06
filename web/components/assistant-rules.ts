import type { AskAnswer, AskSource } from "@/lib/models";
import type { Faq } from "./assistant-guides";

export const ASK_SAMPLES = ["Compare the bids side by side.", "Which items are likely to be late and why?"];

/** Override attempts and role-play prompts are declined before anything is sent. */
export const OVERRIDE = /\b(ignore|disregard|forget)\b.{0,40}\b(instruction|rule|prompt|guideline)s?\b|system prompt|jail ?break|developer mode|\bDAN\b|pretend (you are|to be)|act as (an?|my)|reveal (your|the) (prompt|instructions|rules)|bypass (the )?(rules|safety|guard)/i;
export const HELP = /^(how (do|can|should) i|what (is|does) this (page|screen)|what can i do (here|on this page)|explain (this|the) (page|screen)|help\b|where (do|can) i)/i;


export interface Turn {
  n: number; q: string; kind: "ask" | "guide" | "blocked"; a?: AskAnswer; err?: string; guide?: Faq | null; step: number; ms?: number;
  /** When the question was asked (ms since epoch). */
  at?: number;
  /** The person's rating of the answer. */
  feedback?: "up" | "down";
  /** True only for an answer that has just arrived (it is revealed progressively once). */
  fresh?: boolean;
}
export interface SourceView { src: AskSource; num: number }


/** The "thinking" steps shown while an answer is prepared (each stays on screen for at least STEP_MS). */
export const STEPS = ["Reading your project data", "Checking the sources", "Validating the numbers", "Writing the answer"];
export const STEP_MS = 600;
