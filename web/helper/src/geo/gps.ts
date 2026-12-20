// OWNER: M4. M4-04: GPS watch. Raw coordinates stay in memory on the device (NFR-08): nothing here logs or sends them.
export interface Fix { lat: number; lon: number; accuracy_m: number; heading: number | null }
/** denied = permission blocked; unavailable = phone location service is off; timeout = still searching (watch keeps running). */
export type GpsError = 'denied' | 'unavailable' | 'timeout';

export interface GpsHandle { stop(): void }

/** Demo/test only: ?lat=12.945&lon=80.065&acc=20 simulates a fix (used when pack.demo is true). */
export function parseSim(search: string): Fix | null {
  const p = new URLSearchParams(search);
  const lat = parseFloat(p.get('lat') ?? ''), lon = parseFloat(p.get('lon') ?? '');
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
  const acc = parseFloat(p.get('acc') ?? '20');
  const hd = p.get('heading');
  return { lat, lon, accuracy_m: Number.isFinite(acc) ? acc : 20, heading: hd !== null && Number.isFinite(parseFloat(hd)) ? parseFloat(hd) : null };
}

export const GOOD_ENOUGH_M = 30;     // stop watching once this accurate (saves battery)
/** Fixes coarser than this are not a location yet (the pack's gps_max_error_m is 500); the watch keeps searching. */
export const USABLE_FIX_M = 500;
export const WATCH_LIMIT_MS = 90_000;

export function startGps(o: { onFix: (f: Fix) => void; onError: (e: GpsError) => void; sim?: Fix | null }): GpsHandle {
  if (o.sim) { const id = setTimeout(() => o.onFix(o.sim!), 250); return { stop: () => clearTimeout(id) }; }
  if (!('geolocation' in navigator)) { o.onError('unavailable'); return { stop() {} }; }
  let watchId: number | null = null; let limit: ReturnType<typeof setTimeout> | null = null; let gotFix = false;
  let stopped = false;
  const stop = () => {
    stopped = true;
    if (watchId !== null) navigator.geolocation.clearWatch(watchId);
    if (limit) clearTimeout(limit);
    watchId = null; limit = null;
  };
  const take = (p: GeolocationPosition) => {
    if (stopped) return;
    if (p.coords.accuracy <= USABLE_FIX_M) gotFix = true;
    const moving = (p.coords.speed ?? 0) > 1;                       // heading is only meaningful while moving
    o.onFix({ lat: p.coords.latitude, lon: p.coords.longitude, accuracy_m: p.coords.accuracy, heading: moving && p.coords.heading !== null && !Number.isNaN(p.coords.heading) ? p.coords.heading : null });
    if (p.coords.accuracy <= GOOD_ENOUGH_M) stop();
  };
  // A quick network/Wi-Fi fix first, so the screen does not wait for a cold satellite lock. The accurate watch below keeps refining it.
  navigator.geolocation.getCurrentPosition?.(take, () => { /* the watch reports errors */ }, { enableHighAccuracy: false, timeout: 15_000, maximumAge: 120_000 });
  watchId = navigator.geolocation.watchPosition(
    take,
    (e) => o.onError(e.code === 1 ? 'denied' : e.code === 2 ? 'unavailable' : 'timeout'),
    { enableHighAccuracy: true, timeout: 10_000, maximumAge: 5_000 },
  );
  // The watch stops after WATCH_LIMIT_MS to save battery, but only once a usable fix exists. Otherwise it keeps searching.
  const arm = () => { limit = setTimeout(() => { if (gotFix) stop(); else arm(); }, WATCH_LIMIT_MS); };
  arm();
  return { stop };
}

export const accuracyBucket = (m: number): 'lt50' | 'lt200' | 'lt500' => (m < 50 ? 'lt50' : m < 200 ? 'lt200' : 'lt500');
