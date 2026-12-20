// Regression: the watch must not stop at the 90 s limit while no fix has arrived (the phone then waited forever on
// "Finding your location"). Once a fix exists, the limit still stops the watch to save battery.
import { describe, it, expect, vi, afterEach } from 'vitest';
import { startGps, WATCH_LIMIT_MS } from '../src/geo/gps';
// CI runs this file in a plain Node environment (no navigator): provide an empty one so the mock can be defined.
if (!('navigator' in globalThis)) Object.defineProperty(globalThis, 'navigator', { value: {}, configurable: true });

type Ok = (p: { coords: { latitude: number; longitude: number; accuracy: number; speed: number | null; heading: number | null } }) => void;

function mockGeolocation() {
  let ok: Ok | null = null;
  const clearWatch = vi.fn();
  Object.defineProperty(globalThis.navigator, 'geolocation', {
    configurable: true,
    value: { watchPosition: vi.fn((o: Ok) => { ok = o; return 7; }), clearWatch },
  });
  return { clearWatch, fix: (accuracy: number) => ok?.({ coords: { latitude: 13, longitude: 80, accuracy, speed: null, heading: null } }) };
}

afterEach(() => { vi.useRealTimers(); });

describe('GPS watch limit', () => {
  it('keeps searching past the limit when no fix has arrived', () => {
    vi.useFakeTimers();
    const g = mockGeolocation();
    startGps({ onFix: () => {}, onError: () => {} });
    vi.advanceTimersByTime(WATCH_LIMIT_MS + 1000);
    expect(g.clearWatch).not.toHaveBeenCalled();
  });

  it('stops at the limit once a fix exists', () => {
    vi.useFakeTimers();
    const g = mockGeolocation();
    const onFix = vi.fn();
    startGps({ onFix, onError: () => {} });
    g.fix(120);                                    // poor fix: keeps watching for a better one
    vi.advanceTimersByTime(WATCH_LIMIT_MS + 1000);
    expect(onFix).toHaveBeenCalledTimes(1);
    expect(g.clearWatch).toHaveBeenCalledWith(7);
  });
});
