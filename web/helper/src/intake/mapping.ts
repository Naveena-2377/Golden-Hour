// Pure mapping from the server's validated turn to the engine's answers and to the situation facts.
import type { Answers } from 'engine';
import { ENGINE_FIELDS } from './plan';

export interface Extracted { id: string; value: string; from_text: string }

/** Engine answer updates from extracted items (casualties, awake, breathing, canWalk). Signs come separately. */
export function engineUpdates(extracted: Extracted[]): { key: keyof Answers; value: string }[] {
  const out: { key: keyof Answers; value: string }[] = [];
  for (const e of extracted) {
    if ((ENGINE_FIELDS as string[]).includes(e.id)) out.push({ key: e.id as keyof Answers, value: e.value });
  }
  return out;
}

/** Situation facts (head_impact, bleeding_amount, ...) keyed by plan id. Engine fields are never included. */
export function situationFacts(extracted: Extracted[]): Record<string, string> {
  const out: Record<string, string> = {};
  for (const e of extracted) {
    if (!(ENGINE_FIELDS as string[]).includes(e.id) && e.id !== 'signs' && e.id !== 'transport') out[e.id] = e.value;
  }
  return out;
}

/** Union of signs already chosen and new ones, in tile order. */
export function mergeSigns(current: string[] | undefined, added: string[]): string[] {
  const set = new Set([...(current ?? []), ...added]);
  return [...set].sort();
}

/** What the server is allowed to see: engine answers and situation facts, nothing else. */
export function knownFor(answers: Answers, facts: Record<string, string>): Record<string, unknown> {
  const known: Record<string, unknown> = { ...facts };
  for (const k of ENGINE_FIELDS) { const v = answers[k]; if (v !== undefined) known[k] = v; }
  if (answers.signs !== undefined) known.signs = answers.signs;
  return known;
}
