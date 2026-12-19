// Navigation state. A pure reducer plus a tiny subscribable store (no React here).
// Rules that matter for safety:
//  - origin (incident location) and position (moving GPS location) are separate fields.
//  - destination changes only through the destinationSet action. A reroute never changes it.
//  - a reroute is requested only on deviation > DEVIATION_THRESHOLD_M, and never less than
//    REROUTE_MIN_INTERVAL_MS after the previous request, and never while one is in flight.
import type { LatLon } from './geodesy';
import { isDeviated, mayReroute } from './routeDeviation';
import { routeProgress, type RouteProgress } from './routeProgress';
import type { RouteFailure, RouteResult } from './routeClient';

export interface Destination { lat: number; lon: number; name: string }

export interface ActiveRoute {
  result: RouteResult;
  /** true when this is the last road route shown from localStorage because routing failed. */
  fromCache: boolean;
  /** epoch ms of the cached road route (only when fromCache). */
  savedAt: number | null;
}

export interface RouteRequest {
  id: number;
  kind: 'initial' | 'reroute';
  from: LatLon;
  to: Destination;
}

export interface NavState {
  origin: LatLon | null;
  destination: Destination | null;
  position: LatLon | null;
  positionAt: number | null;
  route: ActiveRoute | null;
  request: RouteRequest | null;
  requestCounter: number;
  inFlight: boolean;
  lastRequestAt: number | null;
  rerouteCount: number;
  lastFailure: RouteFailure | null;
}

export const initialNavState: NavState = {
  origin: null,
  destination: null,
  position: null,
  positionAt: null,
  route: null,
  request: null,
  requestCounter: 0,
  inFlight: false,
  lastRequestAt: null,
  rerouteCount: 0,
  lastFailure: null,
};

export type NavAction =
  | { type: 'originSet'; origin: LatLon | null }
  | { type: 'destinationSet'; destination: Destination | null; at: number }
  | { type: 'positionUpdated'; position: LatLon; at: number }
  | { type: 'routeResolved'; requestId: number; route: ActiveRoute }
  | { type: 'routeFailed'; requestId: number; reason: RouteFailure }
  | { type: 'reset' };

/** Starts a route request when none is in flight, the debounce allows it, and a route is needed or deviated. */
function maybeRequest(state: NavState, at: number): NavState {
  if (!state.destination || !state.position) return state;
  if (state.inFlight) return state;
  const needsRoute = state.route === null;
  const deviated = !!state.route && isDeviated(state.route.result.coordinates, state.position);
  if (!needsRoute && !deviated) return state;
  if (!mayReroute(state.lastRequestAt, at, false)) return state;
  const id = state.requestCounter + 1;
  return {
    ...state,
    requestCounter: id,
    inFlight: true,
    lastRequestAt: at,
    rerouteCount: needsRoute ? state.rerouteCount : state.rerouteCount + 1,
    request: { id, kind: needsRoute ? 'initial' : 'reroute', from: state.position, to: state.destination },
  };
}

export function navReducer(state: NavState, action: NavAction): NavState {
  switch (action.type) {
    case 'originSet':
      return { ...state, origin: action.origin };
    case 'destinationSet': {
      // Bumping the counter makes any request for the previous destination stale.
      const next: NavState = {
        ...state,
        destination: action.destination,
        route: null,
        inFlight: false,
        lastRequestAt: null,
        lastFailure: null,
        requestCounter: state.requestCounter + 1,
        request: null,
      };
      return action.destination ? maybeRequest(next, action.at) : next;
    }
    case 'positionUpdated':
      return maybeRequest({ ...state, position: action.position, positionAt: action.at }, action.at);
    case 'routeResolved': {
      if (action.requestId !== state.requestCounter) return state; // stale: destination or request changed
      // destination is deliberately not touched here
      return { ...state, route: action.route, inFlight: false, lastFailure: action.route.result.reason };
    }
    case 'routeFailed': {
      if (action.requestId !== state.requestCounter) return state;
      return { ...state, inFlight: false, lastFailure: action.reason };
    }
    case 'reset':
      // The incident origin survives closing navigation; destination, route and position do not.
      return { ...initialNavState, origin: state.origin };
  }
}

export function routeProgressOf(state: NavState): RouteProgress | null {
  if (!state.route || !state.position) return null;
  return routeProgress(state.route.result.coordinates, state.position);
}

/**
 * Road ETA for the remaining distance, scaled from OSRM's duration for the whole route.
 * Returns null whenever the value is not a road estimate (mock, or no OSRM duration).
 */
export function roadEtaSeconds(state: NavState): number | null {
  const r = state.route?.result;
  if (!r || r.engine !== 'osrm' || r.estimate || r.durationS === null) return null;
  const p = routeProgressOf(state);
  if (!p) return r.durationS;
  if (p.totalM <= 0) return 0;
  return r.durationS * (p.remainingM / p.totalM);
}

type Listener = () => void;

/** Subscribable wrapper around the reducer, consumed by React through useSyncExternalStore. */
export interface NavStore {
  getState(): NavState;
  dispatch(action: NavAction): void;
  subscribe(listener: Listener): () => void;
}

export function createNavigationStore(initial: NavState = initialNavState): NavStore {
  let state = initial;
  const listeners = new Set<Listener>();
  return {
    getState: () => state,
    dispatch(action) {
      const next = navReducer(state, action);
      if (next === state) return;
      state = next;
      listeners.forEach((l) => l());
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => { listeners.delete(listener); };
    },
  };
}
