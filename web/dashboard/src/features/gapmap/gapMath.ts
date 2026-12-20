// OWNER: M4. Pure helpers shared by the map and the data client. Definitions follow docs/05_API_CONTRACT.md section 4.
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
const round2 = (n: number) => Math.round(n * 100) / 100;
const round3 = (n: number) => Math.round(n * 1000) / 1000;
export function median(xs: number[]): number {
  if (!xs.length) return 0;
  const s = [...xs].sort((a, b) => a - b), m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
}
const EARTH_RADIUS_KM = 6371.0088;
/** Length of a feature's LineString in km (haversine over the vertices). Pipeline segments are sub-km, so km totals are length-weighted. */
export function lengthKm(f: GapFeature): number {
  const c = f.geometry.coordinates; let total = 0;
  for (let i = 1; i < c.length; i++) {
    const [lon1, lat1] = c[i - 1], [lon2, lat2] = c[i];
    const p1 = (lat1 * Math.PI) / 180, p2 = (lat2 * Math.PI) / 180;
    const dp = p2 - p1, dl = ((lon2 - lon1) * Math.PI) / 180;
    const a = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
    total += 2 * EARTH_RADIUS_KM * Math.asin(Math.sqrt(a));
  }
  return total;
}
/**
 * Same definitions as the pipeline output files (verified against red_day.geojson to within ~0.2%):
 * km figures are summed segment length; km_with_gap counts km with gap_min > 0; median and worst use every non-null gap_min.
 * Null gap_min segments count towards total_km but not towards the gap statistics.
 */
export function summarise(features: GapFeature[], meta: { corridor: string; category: Colour; period: Period }): GapSummary {
  const rows = features.map((f) => ({ gap: f.properties.gap_min, len: lengthKm(f) }));
  const gaps = rows.map((r) => r.gap).filter((g): g is number => g !== null);
  const km = (pred: (g: number) => boolean) => round3(rows.reduce((a, r) => a + (r.gap !== null && pred(r.gap) ? r.len : 0), 0));
  return {
    ...meta, total_km: round3(rows.reduce((a, r) => a + r.len, 0)), km_with_gap: km((g) => g > 0),
    median_gap_min: round2(median(gaps)), worst_gap_min: gaps.length ? round2(Math.max(...gaps)) : 0,
    km_over_10: km((g) => g > 10), km_over_20: km((g) => g > 20), km_over_30: km((g) => g > 30),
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
