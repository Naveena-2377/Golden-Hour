// OWNER: M2. docs/02_ARCHITECTURE.md section 9.4. STARTER: M2-04 hardens and tests this.
import type { Pack, PackPoint, SnapResult, Period } from './types';

const R = 6371000;
export function haversine(aLat: number, aLon: number, bLat: number, bLon: number): number {
  const rad = (d: number) => (d * Math.PI) / 180;
  const dLat = rad(bLat - aLat), dLon = rad(bLon - aLon);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(aLat)) * Math.cos(rad(bLat)) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}

export function snapToPoint(
  pack: Pack, pos: { lat: number; lon: number; accuracy_m: number }, _heading?: number | null,
): SnapResult {
  if (pos.accuracy_m > pack.rules.thresholds.gps_max_error_m) return { status: 'need_manual' };
  let best: PackPoint | undefined; let bestD = Infinity;
  for (const p of pack.points) {
    const d = haversine(pos.lat, pos.lon, p.lat, p.lon);
    if (d < bestD) { best = p; bestD = d; }
  }
  if (!best || bestD > pack.rules.thresholds.off_corridor_m) return { status: 'off_coverage', distance_m: bestD };
  // TODO(M2): direction handling - use heading if moving; else flag ambiguous_direction when F and R
  // points at this km give different suggestions, so the UI can ask "Which side are you on?".
  return { status: 'fixed', point: best, distance_m: bestD };
}

export function currentPeriod(pack: Pack, nowLocal: Date): Period {
  const mins = nowLocal.getHours() * 60 + nowLocal.getMinutes();
  const t = (s: string) => { const [h, m] = s.split(':').map(Number); return h * 60 + m; };
  const from = t(pack.speed.night_from), to = t(pack.speed.night_to);
  const night = from > to ? mins >= from || mins < to : mins >= from && mins < to;
  return night ? 'night' : 'day';
}
