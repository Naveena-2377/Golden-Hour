// OWNER: M4. Pure helpers shared by the map and the mock API. Definitions follow docs/05_API_CONTRACT.md section 4.
import type { Colour, GapFeature, GapSummary, Period, Stretch } from '../../../../../contracts/api.types';

export interface Bin { id: string; min: number; max: number; color: string; label: string }
/** Legend bins in minutes of extra travel. Numbers are always shown next to the colour (never colour alone). */
export const BINS: Bin[] = [
  { id: 'b0', min: 0, max: 5, color: '#2e7d32', label: '0–5' },
  { id: 'b1', min: 5, max: 10, color: '#f9a825', label: '5–10' },
  { id: 'b2', min: 10, max: 20, color: '#ef6c00', label: '10–20' },
  { id: 'b3', min: 20, max: 30, color: '#c62828', label: '20–30' },
  { id: 'b4', min: 30, max: Infinity, color: '#4a148c', label: '30+' },
];
export const NO_HOSPITAL = { color: '#6b7280', label: 'No suitable hospital found' };
export const binFor = (gap: number | null): Bin | null => (gap === null ? null : BINS.find((b) => gap >= b.min && gap < b.max) ?? BINS[BINS.length - 1]);

const round1 = (n: number) => Math.round(n * 10) / 10;
export function median(xs: number[]): number {
  if (!xs.length) return 0;
  const s = [...xs].sort((a, b) => a - b), m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}
export function summarise(features: GapFeature[], meta: { corridor: string; category: Colour; period: Period }): GapSummary {
  const gaps = features.map((f) => f.properties.gap_min).filter((g): g is number => g !== null);
  return {
    ...meta, total_km: features.length, km_with_gap: gaps.length,
    median_gap_min: round1(median(gaps)), worst_gap_min: gaps.length ? Math.max(...gaps) : 0,
    km_over_10: gaps.filter((g) => g > 10).length, km_over_20: gaps.filter((g) => g > 20).length, km_over_30: gaps.filter((g) => g > 30).length,
  };
}
/** Contiguous kilometres (per direction) with gap_min >= minGap, worst first. km_to is the END of the last kilometre (contract example: 78 -> 86 = 8 km). */
export function stretchesFrom(features: GapFeature[], minGap: number): Stretch[] {
  const out: Stretch[] = [];
  for (const dir of ['F', 'R'] as const) {
    const pts = features.filter((f) => f.properties.dir === dir && f.properties.gap_min !== null && f.properties.gap_min >= minGap).sort((a, b) => a.properties.km - b.properties.km);
    let run: GapFeature[] = [];
    const close = () => {
      if (!run.length) return;
      const g = run.map((f) => f.properties.gap_min as number);
      out.push({ dir, km_from: run[0].properties.km, km_to: run[run.length - 1].properties.km + 1, length_km: run.length, max_gap_min: Math.max(...g), mean_gap_min: round1(g.reduce((a, b) => a + b, 0) / g.length) });
      run = [];
    };
    for (const f of pts) { if (run.length && f.properties.km - run[run.length - 1].properties.km !== 1) close(); run.push(f); }
    close();
  }
  return out.sort((a, b) => b.max_gap_min - a.max_gap_min);
}
