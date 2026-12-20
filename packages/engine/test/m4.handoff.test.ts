// M2 -> M4 synthetic integration handoff expectations (Task 20, M2 side).
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import {
  SelectionInputError,
  currentPeriod,
  select,
  snapToPoint,
} from '../src/index';

const readJson = (path: string) => JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8'));
const basePack = readJson('../../../contracts/fixtures/pack.sample.json');
const clonePack = () => structuredClone(basePack);
const point = (pack: any, id: string) => pack.points.find((p: any) => p.id === id);

describe('M4 integration handoff scenarios (synthetic pack)', () => {
  it('selects the nearest Level 1 for red and reports a sooner stabilise hospital as an option', () => {
    const pack = clonePack();
    const result = select({
      colour: 'red',
      point: point(pack, 'P0420F'),
      pack,
      exceptions: [],
      now: '2026-12-16T10:00:00Z',
      period: 'day',
    });
    expect(result).toEqual({
      plan: [{ hospital_id: 'H001', seconds: 1320, metres: 18400, from: null }],
      alternatives: ['H003', 'H002'],
      reason: 'L1_NEAREST',
      skipped: [],
      stabilise_option: {
        hospital_id: 'H003',
        seconds: 300,
        metres: 3500,
        from: null,
        status: 'requires_protocol',
        transfer: { hospital_id: 'H001', seconds: 1400, metres: 22000, from: 'H003' },
      },
    });
  });

  it('applies an active capability exception and ignores expired ones', () => {
    const pack = clonePack();
    const active = {
      id: 1,
      hospital_id: 'H002',
      capability: 'ct' as const,
      from_ts: '2026-12-16T00:00:00Z',
      until_ts: '2026-12-17T00:00:00Z',
      note: 'CT under maintenance (sample)',
    };
    const scenario = select({
      colour: 'red',
      point: point(pack, 'P0800F'),
      pack,
      exceptions: [active],
      now: '2026-12-16T10:00:00Z',
      period: 'day',
    });
    expect(scenario).toEqual({
      plan: [{ hospital_id: 'H001', seconds: 2700, metres: 41000, from: null }],
      alternatives: ['H004', 'H003'],
      reason: 'L1_NEAREST',
      stabilise_option: {
        hospital_id: 'H004',
        seconds: 900,
        metres: 11000,
        from: null,
        status: 'requires_protocol',
        transfer: { hospital_id: 'H001', seconds: 1200, metres: 21000, from: 'H004' },
      },
      skipped: [
        {
          hospital_id: 'H002',
          capability: 'ct',
          until_ts: '2026-12-17T00:00:00Z',
        },
      ],
    });
    const expired = select({
      colour: 'red',
      point: point(pack, 'P0800F'),
      pack,
      exceptions: [active],
      now: '2026-12-17T00:00:00Z',
      period: 'day',
    });
    expect(expired.reason).toBe('L1_NEAREST');
    expect(expired.plan.map((leg) => leg.hospital_id)).toEqual(['H001']);
    expect(expired.stabilise_option?.hospital_id).toBe('H002');
    expect(expired.skipped).toEqual([]);
  });

  it('applies the night multiplier once to first and second legs', () => {
    const pack = clonePack();
    pack.speed.night = 1.5;
    const result = select({
      colour: 'red',
      point: point(pack, 'P0420F'),
      pack,
      exceptions: [],
      now: '2026-12-16T10:00:00Z',
      period: 'night',
    });
    expect(result.plan[0]).toEqual({
      hospital_id: 'H001',
      seconds: 1980,
      metres: 18400,
      from: null,
    });
    expect(result.stabilise_option?.seconds).toBe(450);
    expect(result.stabilise_option?.transfer).toEqual({
      hospital_id: 'H001',
      seconds: 2100,
      metres: 22000,
      from: 'H003',
    });
  });

  it('rejects a required missing h2h route instead of fabricating one', () => {
    const pack = clonePack();
    delete pack.h2h.H002.H001;
    expect(() =>
      select({
        colour: 'red',
        point: point(pack, 'P0800F'),
        pack,
        exceptions: [],
        now: '2026-12-16T10:00:00Z',
        period: 'day',
      }),
    ).toThrow(SelectionInputError);
  });

  it('classifies day/night boundaries using local clock and pack window', () => {
    const pack = clonePack();
    expect(currentPeriod(pack, new Date(2026, 11, 16, 19, 59))).toBe('day');
    expect(currentPeriod(pack, new Date(2026, 11, 16, 20, 0))).toBe('night');
    expect(currentPeriod(pack, new Date(2026, 11, 17, 5, 59))).toBe('night');
    expect(currentPeriod(pack, new Date(2026, 11, 17, 6, 0))).toBe('day');
    const equal = clonePack();
    equal.speed.night_to = equal.speed.night_from;
    expect(currentPeriod(equal, new Date(2026, 11, 16, 23, 0))).toBe('day');
  });

  it('handles on-corridor, poor accuracy, off-corridor and ambiguity outcomes', () => {
    const pack = clonePack();
    const p = point(pack, 'P0420F');
    const onCorridor = snapToPoint(pack, { lat: p.lat, lon: p.lon, accuracy_m: 10 });
    expect(onCorridor.status).toBe('fixed');
    expect(onCorridor).not.toHaveProperty('ambiguous_direction');
    expect(
      snapToPoint(pack, { lat: p.lat, lon: p.lon, accuracy_m: 501 }),
    ).toEqual({ status: 'need_manual' });
    expect(
      snapToPoint(pack, { lat: 13.5, lon: 80.8, accuracy_m: 10 }),
    ).toMatchObject({ status: 'off_coverage' });

    const ambiguous = clonePack();
    ambiguous.points.push({
      ...point(ambiguous, 'P0420F'),
      id: 'P0420R',
      dir: 'R',
    });
    const result = snapToPoint(ambiguous, { lat: p.lat, lon: p.lon, accuracy_m: 10 });
    expect(result.status).toBe('fixed');
    expect(result.ambiguous_direction).toBe(true);
    expect(result.point?.id).toBe('P0420F');
  });
});
