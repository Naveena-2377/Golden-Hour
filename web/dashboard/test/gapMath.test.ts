import { describe, it, expect } from 'vitest';
import type { GapFeature } from '../../../contracts/api.types';
import { binFor, summarise, stretchesFrom, median, lengthKm } from '../src/features/gapmap/gapMath';

// Each test feature is a single ~1.1 km north-south line (0.1 degrees of latitude).
const feat = (km: number, gap: number | null, dir: 'F' | 'R' = 'F'): GapFeature => ({ type: 'Feature', geometry: { type: 'LineString', coordinates: [[80, 12], [80, 12.1]] },
  properties: { point_id: `P${km}${dir}`, km, dir, category: 'red', period: 'day', gap_min: gap, emergency_id: 'H', emergency_min: 5, suitable_id: gap === null ? null : 'S', suitable_min: gap === null ? null : 5 + gap, black_spot: null } });
const meta = { corridor: 'c', category: 'red' as const, period: 'day' as const };

describe('lengthKm', () => {
  it('0.1 degree of latitude is about 11.1 km', () => expect(lengthKm(feat(1, 0))).toBeCloseTo(11.12, 1));
});
describe('bins and median', () => {
  it('bins are half-open and null is its own class', () => { expect(binFor(0)?.label).toBe('0–5'); expect(binFor(5)?.label).toBe('5–10'); expect(binFor(29.9)?.label).toBe('20–30'); expect(binFor(30)?.label).toBe('30+'); expect(binFor(null)).toBeNull(); });
  it('median even/odd/empty', () => { expect(median([3, 1, 2])).toBe(2); expect(median([1, 2, 3, 4])).toBe(2.5); expect(median([])).toBe(0); });
});
describe('summarise (pipeline definitions: length-weighted km)', () => {
  it('null gaps count towards total_km but not towards gap statistics', () => {
    const L = lengthKm(feat(1, 0));
    const s = summarise([feat(1, 10), feat(2, null), feat(3, 30)], meta);
    expect(s.total_km).toBeCloseTo(3 * L, 2); expect(s.km_with_gap).toBeCloseTo(2 * L, 2);
    expect(s.worst_gap_min).toBe(30); expect(s.median_gap_min).toBe(20); expect(s.km_over_10).toBeCloseTo(L, 2);
  });
  it('km_with_gap counts only gap_min > 0; zero-gap km are in total_km only', () => {
    const L = lengthKm(feat(1, 0));
    const s = summarise([feat(1, 0), feat(2, 4.8), feat(3, 25)], meta);
    expect(s.total_km).toBeCloseTo(3 * L, 2); expect(s.km_with_gap).toBeCloseTo(2 * L, 2);
    expect(s.km_over_20).toBeCloseTo(L, 2); expect(s.km_over_30).toBe(0); expect(s.median_gap_min).toBe(4.8);
  });
});
describe('stretches (contract: km_to is end of last km)', () => {
  it('groups contiguous km, per direction, worst first', () => {
    const s = stretchesFrom([feat(78, 20), feat(79, 35), feat(80, 28), feat(82, 40), feat(10, 12, 'R'), feat(11, 11, 'R'), feat(50, 2)], 10);
    expect(s.map((x) => [x.dir, x.km_from, x.km_to, x.length_km, x.max_gap_min])).toEqual([['F', 82, 83, 1, 40], ['F', 78, 81, 3, 35], ['R', 10, 12, 2, 12]]);
    expect(s[1].mean_gap_min).toBe(27.7);
  });
  it('threshold is inclusive (>=) and null gaps never join', () => { expect(stretchesFrom([feat(1, 10), feat(2, null), feat(3, 10)], 10)).toHaveLength(2); });
});
