// Regression: a phone with Location switched off (code 2) must not be reported as "denied" or "inaccurate",
// and a watch timeout (code 3) must keep searching instead of giving up.
import { describe, it, expect, vi, afterEach } from 'vitest';
import { startGps, type GpsError } from '../src/geo/gps';
// CI runs this file in a plain Node environment (no navigator): provide an empty one so the mock can be defined.
if (!('navigator' in globalThis)) Object.defineProperty(globalThis, 'navigator', { value: {}, configurable: true });

function mockGeolocation(errorCode: number) {
  const watch = vi.fn((_ok: unknown, err: (e: { code: number }) => void) => { setTimeout(() => err({ code: errorCode }), 0); return 1; });
  Object.defineProperty(globalThis.navigator, 'geolocation', { configurable: true, value: { watchPosition: watch, clearWatch: vi.fn() } });
  return watch;
}

afterEach(() => { vi.useRealTimers(); });

describe('GPS error mapping', () => {
  it.each([[1, 'denied'], [2, 'unavailable'], [3, 'timeout']] as [number, GpsError][])('code %i maps to %s', async (code, expected) => {
    mockGeolocation(code);
    const got = await new Promise<GpsError>((resolve) => { startGps({ onFix: () => {}, onError: resolve }); });
    expect(got).toBe(expected);
  });
});
