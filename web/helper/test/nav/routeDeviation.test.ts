import { describe, it, expect } from 'vitest';
import { offRouteDistanceM, isDeviated, mayReroute, DEVIATION_THRESHOLD_M, REROUTE_MIN_INTERVAL_MS } from '../../src/nav/routeDeviation';
import type { LonLat } from '../../src/nav/geodesy';

const ROUTE: LonLat[] = [[80.0, 13.0], [80.01, 13.0]];
// 1 degree of latitude = 111194.93 m, so 0.0005 degree = 55.6 m and 0.0006 degree = 66.7 m.
const OFFSET_55M = { lat: 13.0005, lon: 80.005 };
const OFFSET_67M = { lat: 13.0006, lon: 80.005 };

describe('routeDeviation', () => {
  it('threshold is 60 m and the debounce is 8 s', () => {
    expect(DEVIATION_THRESHOLD_M).toBe(60);
    expect(REROUTE_MIN_INTERVAL_MS).toBe(8000);
  });

  it('perpendicular distance to a straight route', () => {
    expect(offRouteDistanceM(ROUTE, OFFSET_67M)!).toBeCloseTo(66.7, 0);
  });

  it('a point 55.6 m off is not deviated', () => expect(isDeviated(ROUTE, OFFSET_55M)).toBe(false));
  it('a point 66.7 m off is deviated', () => expect(isDeviated(ROUTE, OFFSET_67M)).toBe(true));
  it('a point on the route is not deviated', () => expect(isDeviated(ROUTE, { lat: 13, lon: 80.003 })).toBe(false));
  it('no route means no deviation claim', () => {
    expect(offRouteDistanceM([], OFFSET_67M)).toBeNull();
    expect(isDeviated([], OFFSET_67M)).toBe(false);
  });

  it('mayReroute: first request is always allowed', () => expect(mayReroute(null, 0, false)).toBe(true));
  it('mayReroute: blocked for 7.9 s after the last request', () => expect(mayReroute(1000, 8999, false)).toBe(false));
  it('mayReroute: allowed at exactly 8 s', () => expect(mayReroute(1000, 9000, false)).toBe(true));
  it('mayReroute: blocked while a request is in flight', () => expect(mayReroute(null, 99_999, true)).toBe(false));
});
