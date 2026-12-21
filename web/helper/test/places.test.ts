import { describe, it, expect } from 'vitest';
import { nearestPlace, distanceM, type Place } from '../src/geo/places';

const places: Place[] = [
  { name: 'Alpha', kind: 'village', lat: 13.0, lon: 80.0 },
  { name: 'Beta', kind: 'town', lat: 13.5, lon: 80.5 },
];

describe('nearest place', () => {
  it('picks the closest settlement', () => {
    expect(nearestPlace(places, 13.01, 80.01)?.place.name).toBe('Alpha');
    expect(nearestPlace(places, 13.49, 80.49)?.place.name).toBe('Beta');
  });
  it('distance is about right (1 degree latitude ~ 111 km)', () => {
    expect(distanceM(13, 80, 14, 80) / 1000).toBeCloseTo(111.2, 0);
  });
  it('returns null with no places', () => {
    expect(nearestPlace([], 13, 80)).toBeNull();
  });
});
