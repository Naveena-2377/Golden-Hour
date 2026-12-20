import { describe, it, expect, vi, afterEach } from 'vitest';
import { fetchRoute, loadCachedRoute, saveCachedRoute, type RouteResult } from '../../src/nav/routeClient';

const FROM = { lat: 13.0, lon: 80.0 };
const TO = { lat: 13.0, lon: 80.01 };

function okResponse(body: unknown): Response {
  return { ok: true, status: 200, json: async () => body } as unknown as Response;
}
const OSRM_OK = {
  code: 'Ok',
  routes: [{ distance: 1500.4, duration: 240, geometry: { type: 'LineString', coordinates: [[80.0, 13.0], [80.005, 13.001], [80.01, 13.0]] } }],
};

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

function memoryStorage(): Storage {
  const m = new Map<string, string>();
  return {
    getItem: (k: string) => (m.has(k) ? m.get(k)! : null),
    setItem: (k: string, v: string) => { m.set(k, String(v)); },
    removeItem: (k: string) => { m.delete(k); },
    clear: () => m.clear(),
    key: (i: number) => Array.from(m.keys())[i] ?? null,
    get length() { return m.size; },
  } as Storage;
}

describe('fetchRoute', () => {
  it('no URL: route unavailable, no line, no duration; straight-line distance only', async () => {
    const fetchImpl = vi.fn();
    const r = await fetchRoute(FROM, TO, { baseUrl: '', fetchImpl: fetchImpl as unknown as typeof fetch });
    expect(r.engine).toBe('unavailable');
    expect(r.estimate).toBe(true);
    expect(r.reason).toBe('no_url');
    expect(r.durationS).toBeNull();
    expect(r.coordinates).toEqual([]);
    expect(r.distanceM).toBe(1083); // straight-line, 0.01 degree of longitude at 13 N (display only)
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it('OSRM success: engine osrm, road duration, not an estimate', async () => {
    const fetchImpl = vi.fn(async () => okResponse(OSRM_OK));
    const r = await fetchRoute(FROM, TO, { baseUrl: 'https://osrm.example/', fetchImpl: fetchImpl as unknown as typeof fetch });
    expect(r.engine).toBe('osrm');
    expect(r.estimate).toBe(false);
    expect(r.reason).toBeNull();
    expect(r.durationS).toBe(240);
    expect(r.distanceM).toBe(1500);
    expect(r.coordinates).toHaveLength(3);
    const url = String(fetchImpl.mock.calls[0][0]);
    expect(url).toBe('https://osrm.example/route/v1/driving/80,13;80.01,13?overview=full&geometries=geojson');
  });

  it('OSRM answers with a non-Ok code: unavailable, bad_response', async () => {
    const r = await fetchRoute(FROM, TO, { baseUrl: 'https://osrm.example', fetchImpl: (async () => okResponse({ code: 'NoRoute', routes: [] })) as unknown as typeof fetch });
    expect(r.engine).toBe('unavailable');
    expect(r.reason).toBe('bad_response');
    expect(r.durationS).toBeNull();
    expect(r.coordinates).toEqual([]);
  });

  it('HTTP error: unavailable, network', async () => {
    const r = await fetchRoute(FROM, TO, { baseUrl: 'https://osrm.example', fetchImpl: (async () => ({ ok: false, status: 503 }) as unknown as Response) as unknown as typeof fetch });
    expect(r.engine).toBe('unavailable');
    expect(r.reason).toBe('network');
  });

  it('connection failure: unavailable, network', async () => {
    const r = await fetchRoute(FROM, TO, { baseUrl: 'https://osrm.example', fetchImpl: (async () => { throw new TypeError('Failed to fetch'); }) as unknown as typeof fetch });
    expect(r.engine).toBe('unavailable');
    expect(r.reason).toBe('network');
  });

  it('timeout after 8 s: unavailable with reason timeout', async () => {
    vi.useFakeTimers();
    const fetchImpl = (_url: string, init: RequestInit) => new Promise<Response>((_, reject) => {
      init.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
    });
    const p = fetchRoute(FROM, TO, { baseUrl: 'https://osrm.example', fetchImpl: fetchImpl as unknown as typeof fetch });
    await vi.advanceTimersByTimeAsync(8000);
    const r = await p;
    expect(r.engine).toBe('unavailable');
    expect(r.estimate).toBe(true);
    expect(r.reason).toBe('timeout');
    expect(r.durationS).toBeNull();
    expect(r.coordinates).toEqual([]);
  });

  it('caller abort (unmount) rejects with AbortError and does not return an unavailable result', async () => {
    const ctrl = new AbortController();
    const fetchImpl = (_url: string, init: RequestInit) => new Promise<Response>((_, reject) => {
      init.signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')));
    });
    const p = fetchRoute(FROM, TO, { baseUrl: 'https://osrm.example', signal: ctrl.signal, fetchImpl: fetchImpl as unknown as typeof fetch });
    ctrl.abort();
    await expect(p).rejects.toMatchObject({ name: 'AbortError' });
  });
});

describe('last road route cache (localStorage, timestamped)', () => {
  const dest = { lat: 13.0, lon: 80.01, name: 'Hospital A' };
  const osrm: RouteResult = { coordinates: [[80, 13], [80.01, 13]], engine: 'osrm', estimate: false, distanceM: 1112, durationS: 200, reason: null, fetchedAt: 1_700_000_000_000 };

  it('saves and loads an OSRM route with its timestamp', () => {
    const s = memoryStorage();
    saveCachedRoute(osrm, dest, s);
    const c = loadCachedRoute(s)!;
    expect(c.savedAt).toBe(osrm.fetchedAt);
    expect(c.destination).toEqual(dest);
    expect(c.route.engine).toBe('osrm');
  });

  it('never caches an unavailable route', () => {
    const s = memoryStorage();
    saveCachedRoute({ ...osrm, engine: 'unavailable', coordinates: [], estimate: true, durationS: null }, dest, s);
    expect(loadCachedRoute(s)).toBeNull();
  });

  it('ignores corrupt entries', () => {
    const s = memoryStorage();
    s.setItem('gh.nav.lastRoute.v1', '{not json');
    expect(loadCachedRoute(s)).toBeNull();
  });
});
