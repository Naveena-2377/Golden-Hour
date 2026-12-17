import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { select } from '../src/select';

const rd = (path: string) => JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8'));
const pack: any = rd('../../../contracts/fixtures/pack.sample.json');
const parity: any = rd('../../../tests/parity/select_parity.json');

function applyMutations(target: any, mutations: any[]): void {
  for (const mutation of mutations) {
    const parts = mutation.path.split('.');
    let node = target;
    for (const part of parts.slice(0, -1)) {
      node = Array.isArray(node) ? node[Number(part)] : node[part];
    }
    const last = parts[parts.length - 1];
    const value = structuredClone(mutation.value);
    if (Array.isArray(node)) node[Number(last)] = value;
    else node[last] = value;
  }
}

describe('select cross-language parity cases', () => {
  for (const parityCase of parity.cases) {
    it(parityCase.name, () => {
      const scenario = structuredClone(pack);
      applyMutations(scenario, parityCase.input.mutations);
      const point = scenario.points.find((p: any) => p.id === parityCase.input.point_id);
      const result = select({
        colour: parityCase.input.colour,
        point,
        pack: scenario,
        exceptions: parityCase.input.exceptions,
        now: parityCase.input.now,
        period: parityCase.input.period,
      } as any);
      expect(result).toEqual(parityCase.expected);
    });
  }
});
