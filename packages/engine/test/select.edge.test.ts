import { beforeEach, describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { select, SelectionInputError } from '../src/select';

const rd = (path: string) => JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8'));
const basePack: any = rd('../../../contracts/fixtures/pack.sample.json');
const NOW = '2026-12-16T10:00:00Z';

let pack: any;

beforeEach(() => {
  pack = structuredClone(basePack);
});

function point(packData: any, id = 'P0420F'): any {
  return packData.points.find((p: any) => p.id === id);
}

interface RunOptions {
  colour?: string;
  pointId?: string;
  exceptions?: any[];
  now?: string;
  period?: string;
}

function run(packData: any, options: RunOptions = {}): any {
  return select({
    colour: options.colour !== undefined ? options.colour : 'red',
    point: point(packData, options.pointId ?? 'P0420F'),
    pack: packData,
    exceptions: options.exceptions ?? [],
    now: options.now ?? NOW,
    period: options.period !== undefined ? options.period : 'day',
  } as any);
}

function activeException(
  hospitalId: string,
  capability = 'emergency',
  fromTs = '2026-12-16T00:00:00Z',
  untilTs = '2026-12-17T00:00:00Z',
): any {
  return { id: 1, hospital_id: hospitalId, capability, from_ts: fromTs, until_ts: untilTs };
}

describe('select edge cases', () => {
  it('returns NONE for an empty candidate list', () => {
    for (const colour of ['red', 'yellow', 'green']) {
      point(pack).cands = [];
      expect(run(pack, { colour })).toEqual({
        plan: [],
        alternatives: [],
        reason: 'NONE',
        skipped: [],
        stabilise_option: null,
      });
    }
  });

  it('handles a single candidate', () => {
    point(pack).cands = [['H001', 1320, 18400]];
    expect(run(pack, { colour: 'red' })).toEqual({
      plan: [{ hospital_id: 'H001', seconds: 1320, metres: 18400, from: null }],
      alternatives: [],
      reason: 'L1_NEAREST',
      skipped: [],
      stabilise_option: null,
    });

    point(pack).cands = [['H002', 480, 6000]];
    expect(run(pack, { colour: 'yellow' })).toEqual({
      plan: [{ hospital_id: 'H002', seconds: 480, metres: 6000, from: null }],
      alternatives: [],
      reason: 'PREFERRED',
      skipped: [],
      stabilise_option: null,
    });
  });

  it('falls back when the preferred hospital group is missing', () => {
    point(pack).cands = [['H001', 1320, 18400]];
    let result = run(pack, { colour: 'yellow' });
    expect(result.reason).toBe('PREFERRED');
    expect(result.plan.map((leg: any) => leg.hospital_id)).toEqual(['H001']);
    expect(result.alternatives).toEqual([]);

    point(pack).cands = [['H003', 300, 3500]];
    result = run(pack, { colour: 'yellow' });
    expect(result.reason).toBe('PREFERRED');
    expect(result.plan.map((leg: any) => leg.hospital_id)).toEqual(['H003']);
    expect(result.alternatives).toEqual([]);
  });

  it('returns NONE when every candidate is excluded', () => {
    point(pack).cands = [
      ['H003', 300, 3500],
      ['H002', 480, 6000],
      ['H001', 1320, 18400],
      ['H004', 1800, 26000],
    ];
    const exceptions = ['H003', 'H002', 'H001', 'H004'].map((hid) => activeException(hid));
    expect(run(pack, { colour: 'yellow', exceptions })).toEqual({
      plan: [],
      alternatives: [],
      reason: 'NONE',
      stabilise_option: null,
      skipped: ['H003', 'H002', 'H001', 'H004'].map((hid) => ({
        hospital_id: hid,
        capability: 'emergency',
        until_ts: '2026-12-17T00:00:00Z',
      })),
    });
  });

  it('breaks identical-time ties by ownership before level', () => {
    point(pack).cands = [
      ['H002', 300, 6000],
      ['H003', 300, 3500],
      ['H001', 300, 18400],
      ['H004', 300, 26000],
    ];
    const result = run(pack, { colour: 'yellow' });
    expect(result.plan.map((leg: any) => leg.hospital_id)).toEqual(['H004']);
    expect(result.alternatives).toEqual(['H001', 'H002']);
    expect(result.reason).toBe('PREFERRED');
  });

  it('breaks identical-time and ownership ties by level', () => {
    point(pack).cands = [
      ['H002', 300, 6000],
      ['H004', 300, 26000],
    ];
    const result = run(pack, { colour: 'yellow' });
    expect(result.plan.map((leg: any) => leg.hospital_id)).toEqual(['H004']);
    expect(result.alternatives).toEqual(['H002']);
  });

  it('breaks complete ties by hospital id', () => {
    pack.hospitals.H000 = structuredClone(pack.hospitals.H001);
    point(pack).cands = [
      ['H001', 300, 7000],
      ['H000', 300, 7000],
    ];
    const result = run(pack, { colour: 'red' });
    expect(result.plan).toEqual([
      { hospital_id: 'H000', seconds: 300, metres: 7000, from: null },
    ]);
    expect(result.alternatives).toEqual(['H001']);
    expect(result.reason).toBe('L1_NEAREST');
  });

  it('chooses the nearest Level 1 by road estimate with no distance cut-off', () => {
    point(pack).cands = [
      ['H001', 2400, 90000],
    ];
    const result = run(pack, { colour: 'red' });
    expect(result.reason).toBe('L1_NEAREST');
    expect(result.plan).toEqual([
      { hospital_id: 'H001', seconds: 2400, metres: 90000, from: null },
    ]);
  });

  it('reports a sooner stabilise hospital as a protocol option, never as the plan', () => {
    point(pack).cands = [
      ['H001', 1320, 20001],
      ['H002', 480, 6000],
    ];
    const result = run(pack, { colour: 'red' });
    expect(result.reason).toBe('L1_NEAREST');
    expect(result.plan.map((leg: any) => leg.hospital_id)).toEqual(['H001']);
    expect(result.stabilise_option?.hospital_id).toBe('H002');
    expect(result.stabilise_option?.status).toBe('requires_protocol');
    expect(result.stabilise_option?.transfer.hospital_id).toBe('H001');
    expect(result.stabilise_option?.transfer.metres).toBe(24000);
    expect(result.stabilise_option?.transfer.from).toBe('H002');
  });

  it('reads destination preferences and stabilise levels from rules', () => {
    pack.rules.destination.yellow.prefer = { ownership: 'private', levels: [2] };
    let result = run(pack, { colour: 'yellow' });
    expect(result.plan.map((leg: any) => leg.hospital_id)).toEqual(['H003']);
    expect(result.alternatives).toEqual(['H002', 'H001']);
    expect(result.reason).toBe('PREFERRED');

    pack.rules.destination.green.prefer = { ownership: 'private', levels: [3] };
    result = run(pack, { colour: 'green' });
    expect(result.plan.map((leg: any) => leg.hospital_id)).toEqual(['H003']);
    expect(result.reason).toBe('PREFERRED');

    pack.rules.destination.red.stabilise_levels = [3];
    result = run(pack, { colour: 'red' });
    expect(result.reason).toBe('L1_NEAREST');
    expect(result.plan.map((leg: any) => leg.hospital_id)).toEqual(['H001']);
    expect(result.stabilise_option?.hospital_id).toBe('H002');
  });

  it('rejects a missing hospital reference, even when the candidate is excluded', () => {
    point(pack).cands = [['H999', 100, 1000]];
    expect(() => run(pack)).toThrow(SelectionInputError);
    expect(() => run(pack, { exceptions: [activeException('H999')] })).toThrow(
      SelectionInputError,
    );
  });

  it('rejects duplicate hospital candidates', () => {
    point(pack).cands = [
      ['H001', 1320, 18400],
      ['H001', 1500, 19000],
    ];
    expect(() => run(pack)).toThrow(/duplicate candidate/);
  });

  it.each([-1, -0.01, Infinity, -Infinity, NaN, '100', null, true])(
    'rejects invalid candidate seconds %s',
    (seconds) => {
      point(pack).cands = [['H001', seconds, 18400]];
      expect(() => run(pack)).toThrow(SelectionInputError);
    },
  );

  it.each([-1, Infinity, -Infinity, NaN, '100', null, true])(
    'rejects invalid candidate metres %s',
    (metres) => {
      point(pack).cands = [['H001', 1320, metres]];
      expect(() => run(pack)).toThrow(SelectionInputError);
    },
  );

  it('rejects a malformed candidate tuple', () => {
    point(pack).cands = [['H001', 1320]];
    expect(() => run(pack)).toThrow(SelectionInputError);
  });

  it('rejects a missing h2h entry', () => {
    delete pack.h2h.H002.H001;
    expect(() => run(pack, { pointId: 'P0800F' })).toThrow(/missing h2h route/);
  });

  it.each([
    ['null', null],
    ['string', 'bad'],
    ['one-item', [1500]],
    ['three-items', [1500, 24000, 1]],
    ['negative seconds', [-1, 24000]],
    ['infinite seconds', [Infinity, 24000]],
    ['NaN seconds', [NaN, 24000]],
    ['negative metres', [1500, -5]],
    ['NaN metres', [1500, NaN]],
  ])('rejects an invalid/unreachable second leg (%s)', (_label, route) => {
    pack.h2h.H002.H001 = route;
    expect(() => run(pack, { pointId: 'P0800F' })).toThrow(SelectionInputError);
  });

  it.each([-1, 0, Infinity, -Infinity, NaN, '1.0', null, true])(
    'rejects an invalid speed multiplier %s',
    (multiplier) => {
      pack.speed.day = multiplier;
      expect(() => run(pack)).toThrow(/speed/);
    },
  );

  it.each(['dusk', 'DAY', '', null])('rejects an invalid period %s', (period) => {
    expect(() => run(pack, { period: period as string })).toThrow(/period/);
  });

  it.each(['blue', '', 'Red', null])('rejects an invalid colour %s', (colour) => {
    expect(() => run(pack, { colour: colour as string })).toThrow(/colour/);
  });

  it('accepts an empty exception list', () => {
    const result = run(pack, { colour: 'red', exceptions: [] });
    expect(result.reason).toBe('L1_NEAREST');
    expect(result.skipped).toEqual([]);
  });

  it.each([
    [1, 1],
    [3, 2],
    [5, 3],
    [9, 5],
  ])('rounds first-leg %i seconds at 0.5 multiplier to %i', (baseSeconds, expected) => {
    pack.speed.day = 0.5;
    point(pack).cands = [['H001', baseSeconds, 1000]];
    const result = run(pack, { colour: 'red' });
    expect(result.plan[0].seconds).toBe(expected);
  });

  it.each([
    [5, 3],
    [9, 5],
  ])('rounds second-leg %i seconds at 0.5 multiplier to %i', (routeSeconds, expected) => {
    pack.speed.day = 0.5;
    point(pack, 'P0800F').cands = [
      ['H002', 5, 7000],
      ['H004', 9, 11000],
      ['H001', 2700, 41000],
    ];
    pack.h2h.H002.H001 = [routeSeconds, 24000];
    const result = run(pack, { colour: 'red', pointId: 'P0800F' });
    expect(result.reason).toBe('L1_NEAREST');
    expect(result.plan).toEqual([
      { hospital_id: 'H001', seconds: 1350, metres: 41000, from: null },
    ]);
    expect(result.stabilise_option?.seconds).toBe(3);
    expect(result.stabilise_option?.transfer).toEqual({
      hospital_id: 'H001',
      seconds: expected,
      metres: 24000,
      from: 'H002',
    });
  });

  it('rounds fractional adjusted durations to integer seconds', () => {
    pack.speed.day = 1.25;
    point(pack).cands = [['H001', 10, 1000]];
    const result = run(pack, { colour: 'red' });
    expect(result.plan[0].seconds).toBe(13);
  });

  it('produces the same result for reordered equivalent input records', () => {
    const expected = run(pack, { colour: 'red' });
    point(pack).cands.reverse();
    expect(run(pack, { colour: 'red' })).toEqual(expected);

    const exceptions = [activeException('H002', 'ct')];
    const expectedWithException = run(pack, {
      colour: 'red',
      pointId: 'P0800F',
      exceptions,
    });
    point(pack, 'P0800F').cands.reverse();
    expect(run(pack, { colour: 'red', pointId: 'P0800F', exceptions })).toEqual(
      expectedWithException,
    );
  });

  it('does not mutate the pack, point or exceptions', () => {
    const packBefore = structuredClone(pack);
    const pointBefore = structuredClone(point(pack, 'P0800F'));
    const exceptions = [activeException('H002', 'ct')];
    const exceptionsBefore = structuredClone(exceptions);
    const result = select({
      colour: 'red',
      point: point(pack, 'P0800F'),
      pack,
      exceptions,
      now: NOW,
      period: 'day',
    });
    expect(result.reason).toBe('L1_NEAREST');
    expect(pack).toEqual(packBefore);
    expect(point(pack, 'P0800F')).toEqual(pointBefore);
    expect(exceptions).toEqual(exceptionsBefore);
  });

  it('handles exception boundaries and equivalent UTC timestamps', () => {
    const exception = {
      id: 7,
      hospital_id: 'H002',
      capability: 'ct',
      from_ts: '2026-12-16T10:00:00Z',
      until_ts: '2026-12-16T11:00:00Z',
    };
    expect(run(pack, { colour: 'red', exceptions: [exception] }).skipped).toEqual([
      { hospital_id: 'H002', capability: 'ct', until_ts: '2026-12-16T11:00:00Z' },
    ]);
    expect(
      run(pack, {
        colour: 'red',
        exceptions: [exception],
        now: '2026-12-16T15:30:00+05:30',
      }).skipped,
    ).toEqual([{ hospital_id: 'H002', capability: 'ct', until_ts: '2026-12-16T11:00:00Z' }]);
    expect(
      run(pack, {
        colour: 'red',
        exceptions: [exception],
        now: '2026-12-16T11:00:00Z',
      }).skipped,
    ).toEqual([]);
  });

  it('does not skip for an irrelevant capability', () => {
    const result = run(pack, {
      colour: 'yellow',
      exceptions: [activeException('H002', 'ct')],
    });
    expect(result.skipped).toEqual([]);
    expect(result.reason).toBe('PREFERRED');
    expect(result.plan[0].hospital_id).toBe('H002');
  });

  it.each([
    { hospital_id: 'H002', capability: 'ct', from_ts: 'bad', until_ts: '2026-12-17T00:00:00Z' },
    {
      hospital_id: 'H002',
      capability: 'ct',
      from_ts: '2026-12-17T00:00:00Z',
      until_ts: '2026-12-16T00:00:00Z',
    },
    {
      hospital_id: 'H002',
      capability: 'ct',
      from_ts: '2026-12-16T00:00:00Z',
      until_ts: '2026-12-16T00:00:00Z',
    },
    { hospital_id: 'H002', capability: 'ct', from_ts: '2026-12-16T00:00:00Z' },
    {
      hospital_id: '',
      capability: 'ct',
      from_ts: '2026-12-16T00:00:00Z',
      until_ts: '2026-12-17T00:00:00Z',
    },
  ])('rejects a malformed exception %#', (exception) => {
    expect(() => run(pack, { colour: 'red', exceptions: [exception] })).toThrow(
      SelectionInputError,
    );
  });

  it('rejects a malformed now timestamp', () => {
    expect(() => run(pack, { colour: 'red', exceptions: [], now: 'not-a-timestamp' })).toThrow(
      SelectionInputError,
    );
  });

  it('handles a larger synthetic pack with many candidates deterministically', () => {
    point(pack).cands = [];
    for (let i = 0; i < 100; i += 1) {
      const id = `H${String(i).padStart(3, '0')}`;
      pack.hospitals[id] = {
        ...structuredClone(pack.hospitals.H004),
        level: 2,
        ownership: 'gov',
      };
      point(pack).cands.push([id, 1000 + i, 1000 + i]);
    }
    const first = run(pack, { colour: 'yellow' });
    const second = run(pack, { colour: 'yellow' });
    expect(second).toEqual(first);
    expect(first.reason).toBe('PREFERRED');
    expect(first.plan[0].hospital_id).toBe('H000');
    expect(first.alternatives).toEqual(['H001', 'H002']);
    expect(new Set(first.alternatives).size).toBe(first.alternatives.length);
  });

  it('is reproducible across generated candidate sets', () => {
    let state = 42;
    const random = () => {
      state = (state + 0x6d2b79f5) | 0;
      let t = state;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };

    for (let caseIndex = 0; caseIndex < 50; caseIndex += 1) {
      const ids = ['H001', 'H002', 'H003', 'H004'];
      point(pack).cands = ids.map((id) => [id, Math.floor(random() * 2000), Math.floor(random() * 30000)]);
      const first = run(pack, { colour: ['red', 'yellow', 'green'][caseIndex % 3] });
      const second = run(pack, { colour: ['red', 'yellow', 'green'][caseIndex % 3] });
      expect(second).toEqual(first);
      const candidateIds = point(pack).cands.map((c: any) => c[0]);
      for (const leg of first.plan) expect(candidateIds).toContain(leg.hospital_id);
      expect(new Set(first.alternatives).size).toBe(first.alternatives.length);
      for (const leg of first.plan) expect(leg.seconds).toBeGreaterThanOrEqual(0);
    }
  });
});
