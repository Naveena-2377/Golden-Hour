// Nearest named place for a GPS position, computed on the device from a bundled OpenStreetMap extract (ODbL).
// Nothing is sent anywhere: the coordinates never leave the phone (NFR-08).
export interface Place { name: string; ta?: string; kind: string; lat: number; lon: number }
export interface NearestPlace { place: Place; distance_m: number }

let cache: Promise<Place[]> | null = null;
/** Loads public/places.json once. An empty list means the lookup is unavailable, not that there is no place. */
export function loadPlaces(): Promise<Place[]> {
  if (!cache) {
    cache = fetch(`${import.meta.env.BASE_URL}places.json`).then((r) => (r.ok ? r.json() as Promise<Place[]> : [])).catch(() => []);
  }
  return cache;
}

/** Equirectangular distance in metres: accurate enough over a few tens of km. */
export function distanceM(aLat: number, aLon: number, bLat: number, bLon: number): number {
  const R = 6371000, toRad = Math.PI / 180;
  const x = (bLon - aLon) * toRad * Math.cos(((aLat + bLat) / 2) * toRad);
  const y = (bLat - aLat) * toRad;
  return Math.sqrt(x * x + y * y) * R;
}

export function nearestPlace(places: Place[], lat: number, lon: number): NearestPlace | null {
  let best: NearestPlace | null = null;
  for (const p of places) {
    const d = distanceM(lat, lon, p.lat, p.lon);
    if (!best || d < best.distance_m) best = { place: p, distance_m: d };
  }
  return best;
}

/** "350 m" or "2.4 km" for short English labels. */
export function formatDistance(m: number): string {
  return m < 1000 ? `${Math.round(m)} m` : `${(m / 1000).toFixed(1)} km`;
}
