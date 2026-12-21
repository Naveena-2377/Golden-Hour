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

/** Plain-language direction for people, keyed into i18n (F = increasing km = towards Walajapet). */
export function plainDirKey(dir: Dir): 'dir.towardsWalajapet' | 'dir.towardsChennai' {
  return dir === 'F' ? 'dir.towardsWalajapet' : 'dir.towardsChennai';
}

/** Landmarks on the covered stretch. km values are pack km markers (within 0.5 km of the named place). */
export const LANDMARKS: { km: number; key: 'km.lm.start' | 'km.lm.nemili' | 'km.lm.kanchi' | 'km.lm.walajapet' }[] = [
  { km: 14, key: 'km.lm.start' },
  { km: 38, key: 'km.lm.nemili' },
  { km: 51, key: 'km.lm.kanchi' },
  { km: 105, key: 'km.lm.walajapet' },
];
