import { describe, it, expect } from 'vitest';
import { navReducer, initialNavState, roadEtaSeconds, createNavigationStore, type NavState, type Destination } from '../../src/nav/navigationStore';
import type { RouteResult } from '../../src/nav/routeClient';

const DEST: Destination = { lat: 13.0, lon: 80.01, name: 'Chengalpattu Government Hospital' };
const INCIDENT = { lat: 12.99, lon: 79.99 };
const ON_ROUTE = { lat: 13.0, lon: 80.002 };
const OFF_BY_67M = { lat: 13.0006, lon: 80.004 };

const ROUTE_OSRM: RouteResult = {
  coordinates: [[80.0, 13.0], [80.01, 13.0]],
  engine: 'osrm', estimate: false, distanceM: 1112, durationS: 600, reason: null, fetchedAt: 0,
};

/** Origin, position on the route, destination set at t=1000, initial route resolved. */
function withRoute(): NavState {
  let s = navReducer(initialNavState, { type: 'originSet', origin: INCIDENT });
  s = navReducer(s, { type: 'positionUpdated', position: ON_ROUTE, at: 1000 });
  s = navReducer(s, { type: 'destinationSet', destination: DEST, at: 1000 });
  const id = s.request!.id;
  return navReducer(s, { type: 'routeResolved', requestId: id, route: { result: ROUTE_OSRM, fromCache: false, savedAt: null } });
}

describe('navigationStore: origin and destination', () => {
  it('keeps the incident origin separate from the moving position', () => {
    const s = withRoute();
    expect(s.origin).toEqual(INCIDENT);
    expect(s.position).toEqual(ON_ROUTE);
    expect(s.origin).not.toBe(s.position);
  });

  it('a position update never changes the origin', () => {
    const s = navReducer(withRoute(), { type: 'positionUpdated', position: { lat: 13.001, lon: 80.005 }, at: 9000 });
    expect(s.origin).toEqual(INCIDENT);
  });

  it('the destination does NOT change on reroute', () => {
    let s = withRoute();
    s = navReducer(s, { type: 'positionUpdated', position: OFF_BY_67M, at: 9000 });
    expect(s.request?.kind).toBe('reroute');
    const id = s.request!.id;
    s = navReducer(s, { type: 'routeResolved', requestId: id, route: { result: { ...ROUTE_OSRM, coordinates: [[80.004, 13.0006], [80.01, 13.0]] }, fromCache: false, savedAt: null } });
    expect(s.destination).toEqual(DEST);
    expect(s.route?.result.coordinates[0]).toEqual([80.004, 13.0006]);
  });

  it('a route that fails on reroute leaves the destination intact', () => {
    let s = withRoute();
    s = navReducer(s, { type: 'positionUpdated', position: OFF_BY_67M, at: 9000 });
    s = navReducer(s, { type: 'routeFailed', requestId: s.request!.id, reason: 'network' });
    expect(s.destination).toEqual(DEST);
    expect(s.inFlight).toBe(false);
  });

  it('setting a new destination explicitly replaces it and drops the old route', () => {
    const other: Destination = { lat: 12.9, lon: 80.1, name: 'Other' };
    const s = navReducer(withRoute(), { type: 'destinationSet', destination: other, at: 20_000 });
    expect(s.destination).toEqual(other);
    expect(s.route).toBeNull();
  });

  it('a late result for the previous destination is ignored', () => {
    let s = withRoute();
    s = navReducer(s, { type: 'positionUpdated', position: OFF_BY_67M, at: 9000 });
    const staleId = s.request!.id;
    s = navReducer(s, { type: 'destinationSet', destination: { lat: 12.9, lon: 80.1, name: 'Other' }, at: 9500 });
    s = navReducer(s, { type: 'routeResolved', requestId: staleId, route: { result: ROUTE_OSRM, fromCache: false, savedAt: null } });
    expect(s.route).toBeNull();
  });

  it('reset clears destination and route but keeps the incident origin', () => {
    const s = navReducer(withRoute(), { type: 'reset' });
    expect(s.destination).toBeNull();
    expect(s.route).toBeNull();
    expect(s.position).toBeNull();
    expect(s.origin).toEqual(INCIDENT);
  });
});

describe('navigationStore: reroute debounce', () => {
  it('no request without a destination or a position', () => {
    const s = navReducer(initialNavState, { type: 'positionUpdated', position: ON_ROUTE, at: 1 });
    expect(s.request).toBeNull();
  });

  it('a deviation within 8 s of the last request does not reroute; after 8 s it does, once', () => {
    let s = withRoute(); // last request at t=1000 (initial route)
    s = navReducer(s, { type: 'positionUpdated', position: OFF_BY_67M, at: 2000 });
    expect(s.request?.kind).toBe('initial'); // the earlier request id is still the last one
    const lastId = s.requestCounter;
    s = navReducer(s, { type: 'positionUpdated', position: OFF_BY_67M, at: 8999 });
    expect(s.requestCounter).toBe(lastId);
    s = navReducer(s, { type: 'positionUpdated', position: OFF_BY_67M, at: 9000 });
    expect(s.requestCounter).toBe(lastId + 1);
    expect(s.request?.kind).toBe('reroute');
    expect(s.rerouteCount).toBe(1);
    expect(s.inFlight).toBe(true);
    // still deviated and in flight: no second request
    s = navReducer(s, { type: 'positionUpdated', position: OFF_BY_67M, at: 30_000 });
    expect(s.requestCounter).toBe(lastId + 1);
  });

  it('a position on the route never triggers a reroute', () => {
    let s = withRoute();
    const before = s.requestCounter;
    s = navReducer(s, { type: 'positionUpdated', position: ON_ROUTE, at: 60_000 });
    expect(s.requestCounter).toBe(before);
    expect(s.request?.kind).toBe('initial');
  });
});

describe('navigationStore: road ETA', () => {
  it('halfway along a road route: half of the OSRM duration', () => {
    const s = navReducer(withRoute(), { type: 'positionUpdated', position: { lat: 13.0, lon: 80.005 }, at: 2000 });
    expect(roadEtaSeconds(s)).toBeCloseTo(300, 0);
  });

  it('an unavailable route never gives an ETA', () => {
    let s = navReducer(initialNavState, { type: 'destinationSet', destination: DEST, at: 0 });
    s = navReducer(s, { type: 'positionUpdated', position: ON_ROUTE, at: 1 });
    s = navReducer(s, { type: 'routeResolved', requestId: s.request!.id, route: { result: { ...ROUTE_OSRM, engine: 'unavailable', coordinates: [], estimate: true, durationS: null, reason: 'no_url' }, fromCache: false, savedAt: null } });
    expect(roadEtaSeconds(s)).toBeNull();
  });
});

describe('createNavigationStore', () => {
  it('notifies subscribers on change and not on a no-op', () => {
    const store = createNavigationStore();
    let calls = 0;
    const unsub = store.subscribe(() => { calls++; });
    store.dispatch({ type: 'originSet', origin: INCIDENT });
    store.dispatch({ type: 'originSet', origin: INCIDENT });
    expect(calls).toBe(2);
    unsub();
    store.dispatch({ type: 'reset' });
    expect(calls).toBe(2);
    expect(store.getState().origin).toEqual(INCIDENT);
  });
});
