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
  it('rejects a km that is not on the pack, never guesses', () => { expect(lookupKm(pack, 55, 'F')).toBeNull(); expect(lookupKm(pack, 500, 'F')).toBeNull(); expect(lookupKm(pack, NaN, 'F')).toBeNull(); });
  it('rejects the wrong direction', () => expect(lookupKm(pack, 42, 'R')).toBeNull());
  it('oppositePoint is undefined when only one direction exists', () => expect(oppositePoint(pack, pack.points[0])).toBeUndefined());
});
describe('gps helpers', () => {
  it('parses the simulated fix', () => expect(parseSim('?lat=12.945&lon=80.065&acc=20')).toEqual({ lat: 12.945, lon: 80.065, accuracy_m: 20, heading: null }));
  it('ignores incomplete sim params', () => expect(parseSim('?lat=12.9')).toBeNull());
  it('buckets accuracy without exposing metres', () => { expect(accuracyBucket(10)).toBe('lt50'); expect(accuracyBucket(120)).toBe('lt200'); expect(accuracyBucket(400)).toBe('lt500'); });
  it('engine snaps the sample point and rejects poor/off-corridor fixes', () => {
    expect(snapToPoint(pack, { lat: 12.945, lon: 80.065, accuracy_m: 20 }).status).toBe('fixed');
    expect(snapToPoint(pack, { lat: 12.945, lon: 80.065, accuracy_m: 900 }).status).toBe('need_manual');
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
