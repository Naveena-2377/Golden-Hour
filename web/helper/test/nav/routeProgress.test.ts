import { describe, it, expect } from 'vitest';
import { haversineM, polylineLengthM, projectOntoPolyline } from '../../src/nav/geodesy';
import { routeProgress } from '../../src/nav/routeProgress';

// Expected lengths computed from the spherical formula (R = 6 371 000 m), independent of the code under test.
const DEG = Math.PI / 180;
const R = 6_371_000;
const LON_CENT_AT_13N_M = 0.01 * DEG * R * Math.cos(13 * DEG); // 0.01 degree of longitude at 13 N, about 1083.45 m
const LAT_CENT_M = 0.01 * DEG * R;                             // 0.01 degree of latitude, about 1111.95 m

const STRAIGHT: [number, number][] = [[80.0, 13.0], [80.01, 13.0]];
// Same first leg, then north for 0.01 degree of latitude.
const L_SHAPE: [number, number][] = [[80.0, 13.0], [80.01, 13.0], [80.01, 13.01]];

describe('haversineM (same formula as core_v2/geo.py)', () => {
  it('one degree of latitude is about 111 195 m', () => expect(haversineM(0, 0, 1, 0)).toBeCloseTo(111194.93, 1));
  it('zero distance for the same point', () => expect(haversineM(13, 80, 13, 80)).toBe(0));
  it('0.01 degree of longitude at 13 N matches the spherical formula', () => expect(haversineM(13, 80, 13, 80.01)).toBeCloseTo(LON_CENT_AT_13N_M, 1));
  it('is symmetric', () => expect(haversineM(13, 80, 12.9, 80.2)).toBeCloseTo(haversineM(12.9, 80.2, 13, 80), 6));
});

describe('polylineLengthM', () => {
  it('sums the segments', () => expect(polylineLengthM(STRAIGHT)).toBeCloseTo(LON_CENT_AT_13N_M, 1));
  it('L shape is two legs', () => expect(polylineLengthM(L_SHAPE)).toBeCloseTo(LON_CENT_AT_13N_M + LAT_CENT_M, 1));
});

describe('routeProgress: remaining distance along the polyline', () => {
  it('halfway along a straight route: half remains', () => {
    const p = routeProgress(STRAIGHT, { lat: 13.0, lon: 80.005 })!;
    expect(p.remainingM).toBeCloseTo(LON_CENT_AT_13N_M / 2, 0);
    expect(p.alongM).toBeCloseTo(LON_CENT_AT_13N_M / 2, 0);
    expect(p.offRouteM).toBeCloseTo(0, 1);
    expect(p.totalM).toBeCloseTo(LON_CENT_AT_13N_M, 1);
  });

  it('at the start: the whole route remains', () => {
    const p = routeProgress(STRAIGHT, { lat: 13.0, lon: 80.0 })!;
    expect(p.remainingM).toBeCloseTo(LON_CENT_AT_13N_M, 0);
    expect(p.alongM).toBeCloseTo(0, 1);
  });

  it('past the end: nothing remains (clamped), distance to the end is off route', () => {
    const p = routeProgress(STRAIGHT, { lat: 13.0, lon: 80.02 })!;
    expect(p.remainingM).toBe(0);
    expect(p.alongM).toBeCloseTo(LON_CENT_AT_13N_M, 1);
    expect(p.offRouteM).toBeCloseTo(LON_CENT_AT_13N_M, 0);
  });

  it('before the start: the whole route remains, distance to the start is off route', () => {
    const p = routeProgress(STRAIGHT, { lat: 13.0, lon: 79.99 })!;
    expect(p.remainingM).toBeCloseTo(LON_CENT_AT_13N_M, 0);
    expect(p.offRouteM).toBeCloseTo(LON_CENT_AT_13N_M, 0);
  });

  it('halfway up the second leg of an L-shaped route', () => {
    const p = routeProgress(L_SHAPE, { lat: 13.005, lon: 80.01 })!;
    expect(p.alongM).toBeCloseTo(LON_CENT_AT_13N_M + LAT_CENT_M / 2, 0);
    expect(p.remainingM).toBeCloseTo(LAT_CENT_M / 2, 0);
  });

  it('returns null without a usable polyline', () => {
    expect(routeProgress([], { lat: 13, lon: 80 })).toBeNull();
    expect(routeProgress([[80, 13]], { lat: 13, lon: 80 })).toBeNull();
  });
});

describe('projectOntoPolyline', () => {
  it('reports the segment index of the nearest leg', () => {
    expect(projectOntoPolyline(L_SHAPE, { lat: 13.005, lon: 80.011 })!.segment).toBe(1);
    expect(projectOntoPolyline(L_SHAPE, { lat: 13.0, lon: 80.005 })!.segment).toBe(0);
  });
});
