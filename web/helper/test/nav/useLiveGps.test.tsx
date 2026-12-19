// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { useLiveGps, GPS_OPTIONS } from '../../src/nav/useLiveGps';

type Ok = (p: GeolocationPosition) => void;
type Err = (e: GeolocationPositionError) => void;

let watchCb: { ok: Ok; err: Err } | null;
let geo: { getCurrentPosition: ReturnType<typeof vi.fn>; watchPosition: ReturnType<typeof vi.fn>; clearWatch: ReturnType<typeof vi.fn> };

function position(accuracy: number, lat = 13.0, lon = 80.0): GeolocationPosition {
  return { coords: { latitude: lat, longitude: lon, accuracy, altitude: null, altitudeAccuracy: null, heading: null, speed: null }, timestamp: Date.now() } as GeolocationPosition;
}
function denied(): GeolocationPositionError {
  return { code: 1, message: 'denied', PERMISSION_DENIED: 1, POSITION_UNAVAILABLE: 2, TIMEOUT: 3 } as GeolocationPositionError;
}

beforeEach(() => {
  watchCb = null;
  geo = {
    getCurrentPosition: vi.fn(),
    watchPosition: vi.fn((ok: Ok, err: Err) => { watchCb = { ok, err }; return 7; }),
    clearWatch: vi.fn(),
  };
  Object.defineProperty(navigator, 'geolocation', { value: geo, configurable: true });
});

afterEach(() => {
  vi.useRealTimers();
  Object.defineProperty(navigator, 'geolocation', { value: undefined, configurable: true });
  Object.defineProperty(navigator, 'permissions', { value: undefined, configurable: true });
});

describe('useLiveGps', () => {
  it('starts an initial acquisition and a continuous watch on mount with the required options', () => {
    renderHook(() => useLiveGps(true));
    expect(geo.getCurrentPosition).toHaveBeenCalledTimes(1);
    expect(geo.watchPosition).toHaveBeenCalledTimes(1);
    expect(geo.watchPosition.mock.calls[0][2]).toEqual({ enableHighAccuracy: true, maximumAge: 0, timeout: 15000 });
    expect(GPS_OPTIONS.timeout).toBe(15000);
  });

  it('stops watching on unmount', () => {
    const { unmount } = renderHook(() => useLiveGps(true));
    unmount();
    expect(geo.clearWatch).toHaveBeenCalledWith(7);
  });

  it('does not start when navigation is closed, and stops when it closes', () => {
    const { rerender } = renderHook(({ on }) => useLiveGps(on), { initialProps: { on: false } });
    expect(geo.watchPosition).not.toHaveBeenCalled();
    rerender({ on: true });
    expect(geo.watchPosition).toHaveBeenCalledTimes(1);
    rerender({ on: false });
    expect(geo.clearWatch).toHaveBeenCalledWith(7);
  });

  it('a fix moves status to tracking and records accuracy and time', () => {
    const { result } = renderHook(() => useLiveGps(true));
    act(() => watchCb!.ok(position(12, 13.01, 80.02)));
    expect(result.current.status).toBe('tracking');
    expect(result.current.fix).toMatchObject({ lat: 13.01, lon: 80.02, accuracyM: 12 });
    expect(result.current.accuracyM).toBe(12);
    expect(result.current.lastFixAt).not.toBeNull();
    expect(result.current.accuracyWarning).toBe(false);
  });

  it('permission denied sets status denied', () => {
    const { result } = renderHook(() => useLiveGps(true));
    act(() => watchCb!.err(denied()));
    expect(result.current.status).toBe('denied');
    expect(result.current.permission).toBe('denied');
  });

  it('accuracy worse than 50 m sets the warning; better than 50 clears it', () => {
    const { result } = renderHook(() => useLiveGps(true));
    act(() => watchCb!.ok(position(80)));
    expect(result.current.accuracyWarning).toBe(true);
    act(() => watchCb!.ok(position(50)));
    expect(result.current.accuracyWarning).toBe(false);
  });

  it('a fix older than 15 s is stale', () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useLiveGps(true));
    act(() => watchCb!.ok(position(10)));
    expect(result.current.stale).toBe(false);
    act(() => { vi.advanceTimersByTime(14_000); });
    expect(result.current.stale).toBe(false);
    act(() => { vi.advanceTimersByTime(2_000); });
    expect(result.current.stale).toBe(true);
    act(() => watchCb!.ok(position(10)));
    expect(result.current.stale).toBe(false);
  });

  it('permission revoked mid-trip (Permissions API change) sets status denied', async () => {
    let onchange: (() => void) | null = null;
    const ps = { state: 'granted' as PermissionState, get onchange() { return onchange; }, set onchange(f: (() => void) | null) { onchange = f; } };
    Object.defineProperty(navigator, 'permissions', { value: { query: vi.fn(async () => ps) }, configurable: true });
    const { result } = renderHook(() => useLiveGps(true));
    act(() => watchCb!.ok(position(10)));
    await act(async () => { await Promise.resolve(); });
    expect(result.current.permission).toBe('granted');
    ps.state = 'denied';
    act(() => onchange!());
    expect(result.current.status).toBe('denied');
    expect(result.current.permission).toBe('denied');
  });

  it('no geolocation API: status unavailable', () => {
    Object.defineProperty(navigator, 'geolocation', { value: undefined, configurable: true });
    const { result } = renderHook(() => useLiveGps(true));
    expect(result.current.status).toBe('unavailable');
  });
});
