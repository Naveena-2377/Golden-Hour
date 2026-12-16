import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { select } from '../src/select';

const rd = (p: string) => JSON.parse(readFileSync(new URL(p, import.meta.url), 'utf8'));
const pack = rd('../../../contracts/fixtures/pack.sample.json');
const vec = rd('../../../contracts/vectors/select.json');

describe('select vectors', () => {
  for (const c of vec.cases) {
    it(c.name, () => {
      const i = c.input;
      const pk = structuredClone(pack);
      for (const [k, v] of Object.entries(i.override ?? {})) { const [a, b] = k.split('.'); pk[a][b] = v; }
      const point = pk.points.find((p: any) => p.id === i.point_id);
      expect(select({ colour: i.colour, point, pack: pk, exceptions: i.exceptions, now: i.now, period: i.period }))
        .toEqual(c.expected);
    });
  }
});
