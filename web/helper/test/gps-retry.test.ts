// Regression: after a manual or denied location, "Use my GPS" must start a new locating state, so later GPS fixes are accepted.
import { describe, it, expect } from 'vitest';
import { initState, reducer } from '../src/app/state';

const point = { id: 'P0420F', km: 42, dir: 'F', lat: 12.95, lon: 79.94, cands: [] } as unknown as Parameters<typeof reducer>[1] extends infer A ? A extends { point: infer P } ? P : never : never;

describe('GPS retry', () => {
  it('replaces a manual location with a locating state', () => {
    let s = reducer(initState('en', 'c1'), { type: 'LOC_MANUAL', point });
    expect(s.loc.status).toBe('MANUAL');
    s = reducer(s, { type: 'GPS_RETRY', now: 1000 });
    expect(s.loc.status).toBe('LOCATING');
    expect(s.loc.point).toBeUndefined();
    expect(s.loc.startedAt).toBe(1000);
  });

  it('replaces a denied location with a locating state', () => {
    let s = reducer(initState('en', 'c1'), { type: 'LOC_STATUS', status: 'DENIED' });
    s = reducer(s, { type: 'GPS_RETRY', now: 5 });
    expect(s.loc.status).toBe('LOCATING');
  });
});
