// Reads the six real pipeline output files from disk and checks them against their own summaries and the loader.
import { describe, it, expect } from 'vitest';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Colour, GapCollection, Period } from '../../../contracts/api.types';
import { lengthKm, median, summarise } from '../src/features/gapmap/gapMath';
import { fetchGapFile, filterDirection, getGaps, sourceLabel, gapFileUrl } from '../src/api/client';

const DIR = fileURLToPath(new URL('../public/data/gaps/corridor-x/', import.meta.url));
const FILES = ['red_day', 'red_night', 'yellow_day', 'yellow_night', 'green_day', 'green_night'];
const load = (name: string): GapCollection => JSON.parse(readFileSync(DIR + name + '.geojson', 'utf8')) as GapCollection;
/** Fake fetch that serves the real files from disk by basename. */
const diskFetch = (status = 200) => (async (url: string) => {
  const name = String(url).split('/').pop() ?? '';
  if (status !== 200) return { ok: false, status, json: async () => ({}) };
  return { ok: true, status: 200, json: async () => JSON.parse(readFileSync(DIR + name, 'utf8')) };
}) as unknown as typeof fetch;
const close = (a: number, b: number, relTol: number) => Math.abs(a - b) <= Math.max(0.01, relTol * Math.abs(b));

describe('real gap files on disk', () => {
  it('the folder holds exactly the six expected files', () => {
    expect(readdirSync(DIR).sort()).toEqual(FILES.map((f) => `${f}.geojson`).sort());
  });
  it.each(FILES)('%s parses and has the expected shape', (name) => {
    const f = load(name);
    expect(f.type).toBe('FeatureCollection');
    expect(f.features.length).toBeGreaterThan(0);
    expect(f.meta.synthetic).toBe(false);
    expect(f.meta.run_id).toBe('run-real-001');
    expect(f.features.every((x) => x.geometry.type === 'LineString')).toBe(true);
  });
  it.each(FILES)('%s: category and period match the filename', (name) => {
    const [cat, per] = name.split('_') as [Colour, Period];
    const f = load(name);
    expect(f.summary.category).toBe(cat); expect(f.summary.period).toBe(per);
    expect(f.features.every((x) => x.properties.category === cat && x.properties.period === per)).toBe(true);
  });
  it.each(FILES)('%s: summary matches its features (length-weighted, gap_min > 0 rule)', (name) => {
    const f = load(name), s = f.summary, rows = f.features;
    const len = rows.map(lengthKm);
    const km = (pred: (g: number) => boolean) => rows.reduce((a, x, i) => a + (x.properties.gap_min !== null && pred(x.properties.gap_min) ? len[i] : 0), 0);
    const gaps = rows.map((x) => x.properties.gap_min).filter((g): g is number => g !== null);
    expect(close(s.total_km, len.reduce((a, b) => a + b, 0), 0.005)).toBe(true);
    expect(close(s.km_with_gap, km((g) => g > 0), 0.005)).toBe(true);
    expect(close(s.km_over_10, km((g) => g > 10), 0.005)).toBe(true);
    expect(close(s.km_over_20, km((g) => g > 20), 0.005)).toBe(true);
    expect(close(s.km_over_30, km((g) => g > 30), 0.005)).toBe(true);
    expect(close(s.median_gap_min, median(gaps), 0.001)).toBe(true);
    expect(close(s.worst_gap_min, Math.max(...gaps), 0.001)).toBe(true);
    const re = summarise(rows, { corridor: s.corridor, category: s.category, period: s.period });
    expect(close(re.km_with_gap, s.km_with_gap, 0.005)).toBe(true);
  });
  it.each(FILES)('%s: both directions cover km 14-107 contiguously', (name) => {
    const f = load(name);
    for (const d of ['F', 'R'] as const) {
      const kms = f.features.filter((x) => x.properties.dir === d).map((x) => x.properties.km).sort((a, b) => a - b);
      expect(kms[0]).toBe(14); expect(kms[kms.length - 1]).toBe(107);
      expect(kms.every((k, i) => i === 0 || k - kms[i - 1] === 1)).toBe(true);
    }
  });
});

describe('loader', () => {
  it('builds the file URL from category, period and corridor', () => {
    expect(gapFileUrl('yellow', 'night', '/data/gaps/corridor-x')).toBe('/data/gaps/corridor-x/yellow_night.geojson');
  });
  it('fetchGapFile loads the real red_day file', async () => {
    const f = await fetchGapFile('red', 'day', diskFetch());
    expect(f.summary.category).toBe('red'); expect(f.features).toHaveLength(load('red_day').features.length);
  });
  it('fetchGapFile throws on HTTP failure', async () => {
    await expect(fetchGapFile('red', 'day', diskFetch(404))).rejects.toThrow(/404/);
  });
  it('direction both keeps the file summary; F/R recomputes from the remaining features', () => {
    const f = load('red_day');
    const both = filterDirection(f, 'both');
    expect(both.summaryRecomputed).toBe(false); expect(both.data.summary).toEqual(f.summary);
    const F = filterDirection(f, 'F');
    expect(F.summaryRecomputed).toBe(true);
    expect(F.data.features.every((x) => x.properties.dir === 'F')).toBe(true);
    expect(F.data.features).toHaveLength(94);
    expect(close(F.data.summary.total_km * 2, f.summary.total_km, 0.02)).toBe(true);
  });
  it('getGaps returns the pipeline file with its source and run metadata', async () => {
    const got = await getGaps({ category: 'green', period: 'night', dir: 'both' }, diskFetch());
    expect(got.source).toBe('file'); expect(got.data.summary.km_with_gap).toBe(0);
    expect(sourceLabel('file', got.data.meta)).toBe('Pipeline output (run run-real-001)');
  });
});
