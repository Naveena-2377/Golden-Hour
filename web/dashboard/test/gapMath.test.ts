import { describe, it, expect } from 'vitest';
import raw from '../../../contracts/fixtures/gaps.sample.geojson?raw';
import type { GapCollection, GapFeature } from '../../../contracts/api.types';
import { binFor, summarise, stretchesFrom, median } from '../src/features/gapmap/gapMath';
import { mockGaps } from '../src/api/mocks';

const f = JSON.parse(raw) as GapCollection;
const feat = (km: number, gap: number | null, dir: 'F' | 'R' = 'F'): GapFeature => ({ type: 'Feature', geometry: { type: 'LineString', coordinates: [[80, 12], [80, 12.1]] },
  properties: { point_id: `P${km}${dir}`, km, dir, category: 'red', period: 'day', gap_min: gap, emergency_id: 'H', emergency_min: 5, suitable_id: gap === null ? null : 'S', suitable_min: gap === null ? null : 5 + gap, black_spot: null } });

describe('summarise reproduces the contract fixture summary', () => {
  it('matches fixture numbers', () => expect(summarise(f.features, { corridor: 'corridor-x', category: 'red', period: 'day' })).toEqual(f.summary));
});
describe('bins and median', () => {
  it('bins are half-open and null is its own class', () => { expect(binFor(0)?.label).toBe('0–5'); expect(binFor(5)?.label).toBe('5–10'); expect(binFor(29.9)?.label).toBe('20–30'); expect(binFor(30)?.label).toBe('30+'); expect(binFor(null)).toBeNull(); });
  it('median even/odd/empty', () => { expect(median([3, 1, 2])).toBe(2); expect(median([1, 2, 3, 4])).toBe(2.5); expect(median([])).toBe(0); });
  it('no-hospital km count as affected? NO: they are excluded from median/worst but not from total_km', () => {
    const s = summarise([feat(1, 10), feat(2, null), feat(3, 30)], { corridor: 'c', category: 'red', period: 'day' });
    expect(s.total_km).toBe(3); expect(s.km_with_gap).toBe(2); expect(s.worst_gap_min).toBe(30); expect(s.km_over_10).toBe(1);
  });
});
describe('stretches (contract: km_to is end of last km)', () => {
  it('groups contiguous km, per direction, worst first', () => {
    const s = stretchesFrom([feat(78, 20), feat(79, 35), feat(80, 28), feat(82, 40), feat(10, 12, 'R'), feat(11, 11, 'R'), feat(50, 2)], 10);
    expect(s.map((x) => [x.dir, x.km_from, x.km_to, x.length_km, x.max_gap_min])).toEqual([['F', 82, 83, 1, 40], ['F', 78, 81, 3, 35], ['R', 10, 12, 2, 12]]);
    expect(s[1].mean_gap_min).toBe(27.7);
  });
  it('threshold is inclusive (>=) and null gaps never join', () => { expect(stretchesFrom([feat(1, 10), feat(2, null), feat(3, 10)], 10)).toHaveLength(2); });
  it('fixture: two single-km stretches', () => expect(stretchesFrom(f.features, 10).map((x) => x.km_from)).toEqual([80, 42]));
});
describe('mock API is honest', () => {
  it('red/day returns the fixture; other filters return empty, not invented data', () => {
    expect(mockGaps({ category: 'red', period: 'day', dir: 'both' }).features).toHaveLength(2);
    expect(mockGaps({ category: 'red', period: 'day', dir: 'R' }).features).toHaveLength(0);
    const y = mockGaps({ category: 'yellow', period: 'night', dir: 'both' });
    expect(y.features).toHaveLength(0); expect(y.summary.total_km).toBe(0);
  });
});
