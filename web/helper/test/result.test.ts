// Every select.json vector must produce a renderable result view-model that matches the engine's expected outcome.
import { readFileSync } from 'node:fs';
import { describe, it, expect } from 'vitest';
import type { Pack } from 'engine';
import { buildResultView, pickSaferPoint } from '../src/lib/resultView';

const read = (rel: string) => JSON.parse(readFileSync(new URL(rel, import.meta.url), 'utf8'));
const vectors = read('../../../contracts/vectors/select.json');
const pack = read('../../../contracts/fixtures/pack.sample.json') as Pack;

describe('Result view-model for all select vectors', () => {
  for (const c of vectors.cases) {
    it(c.name, () => {
      const i = c.input, point = pack.points.find((p) => p.id === i.point_id)!;
      const v = buildResultView({ pack, exceptions: i.exceptions, point, colour: i.colour, now: new Date(i.now) });
      expect(v.reason).toBe(c.expected.reason);
      expect(v.legs.map((l) => l.id)).toEqual(c.expected.plan.map((l: { hospital_id: string }) => l.hospital_id));
      expect(v.alternatives.map((l) => l.id)).toEqual(c.expected.alternatives);
      expect(v.skipped.map((s) => s.hospital_id)).toEqual(c.expected.skipped.map((s: { hospital_id: string }) => s.hospital_id));
      expect(v.none).toBe(c.expected.reason === 'NONE');
      expect(v.staged).toBe(c.expected.plan.length > 1 || c.expected.reason === 'NO_L1_FOUND');
      // numbers shown to the person: whole minutes >= 1, km with one decimal
      for (const l of v.legs) { expect(l.minutes).toBeGreaterThanOrEqual(1); expect(l.km).toMatch(/^\d+\.\d$/); }
      expect(v.decisionMs).toBeLessThan(100);                               // NFR-02 (desktop proxy; measure on a phone later)
    });
  }
  it('every hospital shown carries a verification status and a data date (FR-12)', () => {
    const v = buildResultView({ pack, exceptions: [], point: pack.points[0], colour: 'red', now: new Date('2026-12-16T10:00:00Z') });
    for (const l of [...v.legs, ...v.alternatives]) { expect(l.hospital.verification).toBeTruthy(); expect(l.hospital.source_date).toMatch(/^\d{4}-\d{2}-\d{2}$/); }
  });
  it('stale data is flagged once older than stale_data_days', () => {
    const v = buildResultView({ pack, exceptions: [], point: pack.points[0], colour: 'red', now: new Date('2027-06-01T00:00:00Z') });
    expect(v.legs[0].stale).toBe(true);
  });
  it('NONE (every candidate excepted) gives the "Call 108" view, never an empty or guessed result', () => {
    const ex = Object.keys(pack.hospitals).map((id, n) => ({ id: n + 1, hospital_id: id, capability: 'ct' as const, from_ts: '2026-12-16T00:00:00Z', until_ts: '2026-12-17T00:00:00Z' }));
    const v = buildResultView({ pack, exceptions: ex, point: pack.points[0], colour: 'red', now: new Date('2026-12-16T10:00:00Z') });
    expect(v.none).toBe(true); expect(v.reason).toBe('NONE'); expect(v.legs).toEqual([]); expect(v.skipped.length).toBe(4);
  });
  it('pickSaferPoint returns one of the two points', () => {
    const p = pickSaferPoint({ pack, exceptions: [], colour: 'red', now: new Date('2026-12-16T10:00:00Z'), p1: pack.points[0], p2: pack.points[1] });
    expect([pack.points[0], pack.points[1]]).toContain(p);
  });
});

describe('alternatives without a candidate row', () => {
  it('drops the alternative instead of crashing', () => {
    const point = pack.points[0];
    const base = buildResultView({ pack, exceptions: [], point, colour: 'red', now: new Date('2026-12-16T10:00:00Z') });
    const drop = base.alternatives[0]?.id ?? base.legs[0]?.id;
    const trimmed = { ...point, cands: point.cands.filter((c) => c[0] !== drop) };
    const v = buildResultView({ pack, exceptions: [], point: trimmed, colour: 'red', now: new Date('2026-12-16T10:00:00Z') });
    expect(v.alternatives.map((l) => l.id)).not.toContain(drop);
    expect(v.alternatives.every((l) => Number.isFinite(l.seconds))).toBe(true);
  });
});
