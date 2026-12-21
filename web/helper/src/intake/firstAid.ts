// Chooses first-aid cards from what the bystander reported. Rules only: the cards' text comes from the server's
// sourced library, and no model writes instructions. Rules are a draft until a clinician reviews them.
import type { Answers } from 'engine';

export const FIRST_AID_MAX_CARDS = 3;

/** Card ids in priority order (airway and breathing first), capped at FIRST_AID_MAX_CARDS. */
export function firstAidCardIds(answers: Answers, facts: Record<string, string>): string[] {
  const signs = answers.signs ?? [];
  const out: string[] = [];
  const add = (id: string) => { if (!out.includes(id)) out.push(id); };
  if (answers.breathing === 'no') add('fa_not_breathing_cpr');
  else if (answers.awake === 'no' && answers.breathing === 'yes') add('fa_unconscious_breathing');
  if (signs.includes('T01') || signs.includes('T09')) add('fa_severe_bleeding');
  if (signs.includes('T06') || facts.head_impact === 'yes' || facts.crash_mechanism === 'thrown' || facts.crash_mechanism === 'trapped') {
    add('fa_suspected_spinal_injury');
  }
  if (signs.includes('T08') || facts.fracture === 'yes') add('fa_fracture');
  if (facts.burn_area === 'small' || facts.burn_area === 'large') add('fa_burns');
  if (facts.fit_ongoing === 'yes') add('fa_seizure');
  if (facts.poison_detail && facts.poison_detail !== 'unsure') add('fa_poisoning');
  return out.slice(0, FIRST_AID_MAX_CARDS);
}
