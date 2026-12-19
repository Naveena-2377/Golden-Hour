// Pure geometry for live navigation. Straight-line only: nothing here is a road distance.
// haversineM is the same formula as core_v2/geo.py haversine_m (R = 6 371 000 m).

export type LatLon = { lat: number; lon: number };
/** GeoJSON order, as used by route coordinates. */
export type LonLat = [number, number];

export const EARTH_RADIUS_M = 6_371_000;

export function haversineM(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const p1 = (lat1 * Math.PI) / 180, p2 = (lat2 * Math.PI) / 180;
  const dp = p2 - p1;
  const dl = ((lon2 - lon1) * Math.PI) / 180;
  const a = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
  return 2 * EARTH_RADIUS_M * Math.asin(Math.min(1, Math.sqrt(a)));
}

export function segmentLengthM(a: LonLat, b: LonLat): number {
  return haversineM(a[1], a[0], b[1], b[0]);
}

export function polylineLengthM(coords: readonly LonLat[]): number {
  let total = 0;
  for (let i = 1; i < coords.length; i++) total += segmentLengthM(coords[i - 1], coords[i]);
  return total;
}

export interface Projection {
  /** Index of the segment (coords[i] -> coords[i+1]) that is nearest to the point. */
  segment: number;
  /** Distance from the point to its projection on the polyline, metres (haversine). */
  distanceM: number;
  /** Distance along the polyline from the first vertex to the projection, metres. */
  alongM: number;
}

/**
 * Nearest point on a polyline. Each segment is projected in a local equirectangular plane
 * (accurate to well under a metre at city scale), then distances are measured with haversine.
 * Returns null for an empty or single-point polyline.
 */
export function projectOntoPolyline(coords: readonly LonLat[], p: LatLon): Projection | null {
  if (coords.length < 2) return null;
  const cosLat = Math.cos((p.lat * Math.PI) / 180);
  const mPerDegLat = (Math.PI / 180) * EARTH_RADIUS_M;
  const mPerDegLon = mPerDegLat * cosLat;

  let best: Projection | null = null;
  let cumulative = 0;
  for (let i = 0; i < coords.length - 1; i++) {
    const a = coords[i], b = coords[i + 1];
    const segLen = segmentLengthM(a, b);
    // planar coordinates in metres, relative to the point
    const ax = (a[0] - p.lon) * mPerDegLon, ay = (a[1] - p.lat) * mPerDegLat;
    const bx = (b[0] - p.lon) * mPerDegLon, by = (b[1] - p.lat) * mPerDegLat;
    const dx = bx - ax, dy = by - ay;
    const len2 = dx * dx + dy * dy;
    let t = len2 === 0 ? 0 : -(ax * dx + ay * dy) / len2;
    t = Math.min(1, Math.max(0, t));
    const projLon = a[0] + (b[0] - a[0]) * t;
    const projLat = a[1] + (b[1] - a[1]) * t;
    const distanceM = haversineM(p.lat, p.lon, projLat, projLon);
    if (best === null || distanceM < best.distanceM) {
      best = { segment: i, distanceM, alongM: cumulative + segLen * t };
    }
    cumulative += segLen;
  }
  return best;
}
