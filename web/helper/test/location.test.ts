import { readFileSync } from 'node:fs';
import { describe, it, expect } from 'vitest';
import { snapToPoint, type Pack } from 'engine';
import { lookupKm, oppositePoint } from '../src/geo/kmLookup';
import { parseSim, accuracyBucket } from '../src/geo/gps';
import { initState, reducer } from '../src/app/state';

const pack = JSON.parse(readFileSync(new URL('../public/packs/corridor-x.json', import.meta.url), 'utf8')) as Pack;

describe('kmLookup', () => {
  it('finds km 42 forward', () => expect(lookupKm(pack, 42, 'F')?.id).toBe('P0420F'));
  it('accepts decimals within tolerance', () => expect(lookupKm(pack, 42.3, 'F')?.id).toBe('P0420F'));
  it('rejects a km outside the pack range, never guesses', () => { expect(lookupKm(pack, pack.corridor.km_max + 1, 'F')).toBeNull(); expect(lookupKm(pack, pack.corridor.km_min - 1, 'F')).toBeNull(); expect(lookupKm(pack, 500, 'F')).toBeNull(); expect(lookupKm(pack, NaN, 'F')).toBeNull(); });
  it('rejects a km outside the snap tolerance, never guesses', () => expect(lookupKm(pack, 42.3, 'F', 0.1)).toBeNull());
  it('returns the point in the requested direction only', () => expect(lookupKm(pack, 42, 'R')?.id).toBe('P0420R'));
  it('oppositePoint returns the other carriageway at the same km', () => expect(oppositePoint(pack, pack.points[0])?.id).toBe('P0140R'));
  it('oppositePoint is undefined when no other direction exists at that km', () => expect(oppositePoint(pack, { ...pack.points[0], km: 999 })).toBeUndefined());
});
describe('gps helpers', () => {
  it('parses the simulated fix', () => expect(parseSim('?lat=12.945&lon=80.065&acc=20')).toEqual({ lat: 12.945, lon: 80.065, accuracy_m: 20, heading: null }));
  it('ignores incomplete sim params', () => expect(parseSim('?lat=12.9')).toBeNull());
  it('buckets accuracy without exposing metres', () => { expect(accuracyBucket(10)).toBe('lt50'); expect(accuracyBucket(120)).toBe('lt200'); expect(accuracyBucket(400)).toBe('lt500'); });
  it('engine snaps the sample point and rejects poor/off-corridor fixes', () => {
    const p = pack.points.find((x) => x.id === 'P0420F')!;
    expect(snapToPoint(pack, { lat: p.lat, lon: p.lon, accuracy_m: 20 }).status).toBe('fixed');
    expect(snapToPoint(pack, { lat: p.lat, lon: p.lon, accuracy_m: 900 }).status).toBe('need_manual');
    expect(snapToPoint(pack, { lat: 13.5, lon: 80.5, accuracy_m: 20 }).status).toBe('off_coverage');
  });
});
describe('location flow', () => {
  const asked = (s = initState('en', 'c')) => reducer(reducer(s, { type: 'START', now: 1 }), { type: 'ANSWER', key: 'casualties', value: 'two' });
  it('km entry with colour known goes to RESULT; before colour returns to ASKING', () => {
    const p = pack.points[0];
    expect(reducer(asked(), { type: 'LOC_MANUAL', point: p }).screen).toBe('RESULT');
    expect(reducer(reducer(initState('en', 'c'), { type: 'START', now: 1 }), { type: 'LOC_MANUAL', point: p }).screen).toBe('ASKING');
  });
  it('Back from auto-opened KM_ENTRY does not bounce back into KM_ENTRY', () => {
    let s = asked(); s = reducer(s, { type: 'GOTO', screen: 'KM_ENTRY' });
    s = reducer(s, { type: 'BACK' });
    expect(s.screen).toBe('ASKING');
  });
});
