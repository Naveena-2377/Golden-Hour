// Road routing client. OSRM when a base URL is configured and answers in time; otherwise a
// straight-line MOCK route flagged estimate: true. A mock is never reported as engine "osrm",
// and its straight-line length is never presented as an ETA (durationS is null).
import { haversineM, type LatLon, type LonLat } from './geodesy';

export type RouteEngine = 'osrm' | 'mock';
/** Why a route is a mock. null for a real OSRM route. */
export type RouteFailure = 'no_url' | 'timeout' | 'network' | 'bad_response';

export interface RouteResult {
  /** GeoJSON order: [lon, lat]. */
  coordinates: LonLat[];
  engine: RouteEngine;
  /** true when the numbers are not a road estimate (mock). */
  estimate: boolean;
  distanceM: number;
  /** Road duration from OSRM; null for mock routes. */
  durationS: number | null;
  reason: RouteFailure | null;
  /** epoch ms when the result was produced. */
  fetchedAt: number;
}

export const ROUTE_TIMEOUT_MS = 8_000;

export interface FetchRouteOptions {
  /** Defaults to import.meta.env.VITE_OSRM_URL. An empty string means no routing service. */
  baseUrl?: string;
  /** Caller cancellation (e.g. unmount). Aborting rejects with AbortError. */
  signal?: AbortSignal;
  timeoutMs?: number;
  fetchImpl?: typeof fetch;
  now?: () => number;
}

export function configuredOsrmUrl(): string {
  return (import.meta.env.VITE_OSRM_URL ?? '').trim();
}

function mockRoute(from: LatLon, to: LatLon, reason: RouteFailure, now: number): RouteResult {
  return {
    coordinates: [[from.lon, from.lat], [to.lon, to.lat]],
    engine: 'mock',
    estimate: true,
    distanceM: Math.round(haversineM(from.lat, from.lon, to.lat, to.lon)),
    durationS: null,
    reason,
    fetchedAt: now,
  };
}

function isCoordPair(v: unknown): v is LonLat {
  return Array.isArray(v) && v.length === 2 && typeof v[0] === 'number' && typeof v[1] === 'number' && Number.isFinite(v[0]) && Number.isFinite(v[1]);
}

/** Validates an OSRM /route response. Returns null for anything unexpected. */
export function parseOsrmRoute(body: unknown): { coordinates: LonLat[]; distanceM: number; durationS: number } | null {
  const b = body as { code?: unknown; routes?: unknown } | null;
  if (!b || b.code !== 'Ok' || !Array.isArray(b.routes) || b.routes.length === 0) return null;
  const r = b.routes[0] as { distance?: unknown; duration?: unknown; geometry?: { coordinates?: unknown } } | undefined;
  const coords = r?.geometry?.coordinates;
  if (!Array.isArray(coords) || coords.length < 2 || !coords.every(isCoordPair)) return null;
  if (typeof r?.distance !== 'number' || !Number.isFinite(r.distance) || r.distance < 0) return null;
  if (typeof r?.duration !== 'number' || !Number.isFinite(r.duration) || r.duration < 0) return null;
  return { coordinates: coords as LonLat[], distanceM: r.distance, durationS: r.duration };
}

export async function fetchRoute(from: LatLon, to: LatLon, opts: FetchRouteOptions = {}): Promise<RouteResult> {
  const now = opts.now ?? Date.now;
  const base = (opts.baseUrl ?? configuredOsrmUrl()).replace(/\/+$/, '');
  if (!base) return mockRoute(from, to, 'no_url', now());

  const ctrl = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => { timedOut = true; ctrl.abort(); }, opts.timeoutMs ?? ROUTE_TIMEOUT_MS);
  const onCallerAbort = () => ctrl.abort();
  if (opts.signal?.aborted) ctrl.abort();
  opts.signal?.addEventListener('abort', onCallerAbort);

  try {
    const url = `${base}/route/v1/driving/${from.lon},${from.lat};${to.lon},${to.lat}?overview=full&geometries=geojson`;
    const doFetch = opts.fetchImpl ?? fetch;
    const res = await doFetch(url, { signal: ctrl.signal, headers: { Accept: 'application/json' } });
    if (!res.ok) return mockRoute(from, to, 'network', now());
    let body: unknown;
    try { body = await res.json(); } catch { return mockRoute(from, to, 'bad_response', now()); }
    const parsed = parseOsrmRoute(body);
    if (!parsed) return mockRoute(from, to, 'bad_response', now());
    return { coordinates: parsed.coordinates, engine: 'osrm', estimate: false, distanceM: Math.round(parsed.distanceM), durationS: Math.round(parsed.durationS), reason: null, fetchedAt: now() };
  } catch (e) {
    if (opts.signal?.aborted && !timedOut) throw new DOMException('Route request aborted', 'AbortError');
    return mockRoute(from, to, timedOut ? 'timeout' : 'network', now());
  } finally {
    clearTimeout(timer);
    opts.signal?.removeEventListener('abort', onCallerAbort);
  }
}

// ---- last road route, kept for offline display (timestamped) ----

const CACHE_KEY = 'gh.nav.lastRoute.v1';

export interface CachedRoute {
  savedAt: number;
  destination: { lat: number; lon: number; name: string };
  route: RouteResult;
}

/** Only real OSRM routes are cached. A mock is never "the last route". */
export function saveCachedRoute(route: RouteResult, destination: { lat: number; lon: number; name: string }, storage: Storage | undefined = safeStorage()): void {
  if (route.engine !== 'osrm' || !storage) return;
  try {
    const entry: CachedRoute = { savedAt: route.fetchedAt, destination, route };
    storage.setItem(CACHE_KEY, JSON.stringify(entry));
  } catch { /* storage full or blocked: offline fallback is best effort */ }
}

export function loadCachedRoute(storage: Storage | undefined = safeStorage()): CachedRoute | null {
  if (!storage) return null;
  try {
    const raw = storage.getItem(CACHE_KEY);
    if (!raw) return null;
    const e = JSON.parse(raw) as CachedRoute;
    if (typeof e?.savedAt !== 'number' || !e.route || e.route.engine !== 'osrm' || !Array.isArray(e.route.coordinates)) return null;
    return e;
  } catch { return null; }
}

function safeStorage(): Storage | undefined {
  try { return typeof localStorage === 'undefined' ? undefined : localStorage; } catch { return undefined; }
}
