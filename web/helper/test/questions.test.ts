// Walks every path in contracts/vectors/triage.json through the reducer: UI path must equal engine result.
import { readFileSync } from 'node:fs';
import { describe, it, expect } from 'vitest';
import { triage, type Answers } from 'engine';
import { initState, reducer, ANSWER_ORDER } from '../src/app/state';

const vectors = JSON.parse(readFileSync(new URL('../../../contracts/vectors/triage.json', import.meta.url), 'utf8'));
const cases: { name: string; answers: Answers; expected: { colour?: string } }[] = vectors.cases ?? vectors;

describe('UI flow reaches the same colour as triage vectors', () => {
  for (const c of cases) {
    it(c.name ?? JSON.stringify(c.answers), () => {
      let s = reducer(initState('en', 'x'), { type: 'START', now: 0 });
      for (const k of ANSWER_ORDER) {
        const v = c.answers[k];
        if (v === undefined) continue;
        expect(s.screen, `should still be asking before ${k}`).toBe('ASKING');
        s = reducer(s, { type: 'ANSWER', key: k, value: v });
      }
      expect(triage(s.answers).colour).toBe(c.expected.colour);
      if (c.expected.colour) expect(s.screen).toBe('RESULT');
    });
  }
});
