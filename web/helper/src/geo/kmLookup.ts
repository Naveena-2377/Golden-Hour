// OWNER: M4. FR-05: kilometre-marker fallback. Returns null when the km is not on the covered stretch. Never guesses.
import type { Dir, Pack, PackPoint } from 'engine';

export function lookupKm(pack: Pack, km: number, dir: Dir, tolerance = 0.5): PackPoint | null {
  if (!Number.isFinite(km) || km < pack.corridor.km_min || km > pack.corridor.km_max) return null;
  let best: PackPoint | null = null; let bestD = Infinity;
  for (const p of pack.points) {
    if (p.dir !== dir) continue;
    const d = Math.abs(p.km - km);
    if (d < bestD) { best = p; bestD = d; }
  }
  return best && bestD <= tolerance ? best : null;
}
/** The point at the same km going the other way (for the "which side?" question). */
export function oppositePoint(pack: Pack, p: PackPoint): PackPoint | undefined {
  return pack.points.find((q) => q.km === p.km && q.dir !== p.dir);
}
