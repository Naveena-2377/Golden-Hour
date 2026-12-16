import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { triage } from '../src/triage';

const vec = JSON.parse(readFileSync(new URL('../../../contracts/vectors/triage.json', import.meta.url), 'utf8'));

describe('triage vectors', () => {
  for (const c of vec.cases) it(c.name, () => expect(triage(c.answers)).toEqual(c.expected));
});

describe('all 2^11 tile combinations', () => {
  const tiles = Array.from({ length: 11 }, (_, i) => `T${String(i + 1).padStart(2, '0')}`);
  it('any non-empty set is red; empty set continues to Q5', () => {
    for (let mask = 0; mask < 2 ** 11; mask++) {
      const signs = tiles.filter((_, i) => mask & (1 << i));
      const r = triage({ casualties: 'one', awake: 'yes', signs });
      if (signs.length) { expect(r.colour).toBe('red'); expect(r.reasons).toEqual(signs); }
      else expect(r.next).toBe('Q5');
    }
  });
});
