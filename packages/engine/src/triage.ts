// OWNER: M1. Normative algorithm: docs/02_ARCHITECTURE.md section 9.1. Pure, no DOM.
import type { Answers, TriageResult } from './types';

export function triage(a: Answers): TriageResult {
  if (!a.casualties) return { next: 'Q1', reasons: [] };
  if (a.casualties !== 'one') return { colour: 'red', reasons: ['multiple'] };
  if (!a.awake) return { next: 'Q2', reasons: [] };
  if (a.awake !== 'yes') {
    if (!a.breathing) return { next: 'Q3', reasons: [] };
    return { colour: 'red', reasons: a.breathing === 'yes' ? ['not_responsive'] : ['not_responsive', 'breathing'] };
  }
  if (a.signs === undefined) return { next: 'Q4', reasons: [] };
  if (a.signs.length) return { colour: 'red', reasons: a.signs };
  if (!a.canWalk) return { next: 'Q5', reasons: [] };
  return { colour: a.canWalk === 'yes' ? 'green' : 'yellow', reasons: [] };
}
