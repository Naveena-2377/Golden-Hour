// React binding for the navigation store. Owns route fetching (with abort), the offline cache fallback
// and the derived progress/ETA values. Destination changes only via setDestination.
import { useCallback, useEffect, useMemo, useState, useSyncExternalStore } from 'react';
import type { LatLon } from './geodesy';
import { routeProgressOf, roadEtaSeconds, createNavigationStore, type ActiveRoute, type Destination, type NavStore, type RouteRequest } from './navigationStore';
import { fetchRoute, loadCachedRoute, saveCachedRoute, type RouteResult } from './routeClient';
import type { RouteProgress } from './routeProgress';

export interface NavPosition extends LatLon { at: number }

export interface UseNavigationOptions {
  /** Incident location. Fixed reference; never replaced by the moving position. */
  origin: LatLon | null;
  /** Moving location from useLiveGps (fix.lat/fix.lon/fix.at). */
  position: NavPosition | null;
  /** While false the navigation session is reset and all requests are aborted. */
  enabled: boolean;
}

export interface NavigationApi {
  origin: LatLon | null;
  destination: Destination | null;
  route: ActiveRoute | null;
  progress: RouteProgress | null;
  /** A reroute (or first route) request is in flight. */
  rerouting: boolean;
  /** The route on screen is the last road route from localStorage because routing failed. */
  offlineFallback: boolean;
  /** True when a route was requested and no road route could be obtained. Nothing is drawn. */
  routeUnavailable: boolean;
  /** Seconds of road ETA, or null. Null whenever the route is unavailable. */
  etaSeconds: number | null;
  /** The distance on screen is a road distance. False for straight-line values. */
  distanceIsRoad: boolean;
  /** Metres: remaining road distance when a road route exists, else the straight-line distance (label it). */
  distanceM: number | null;
  setDestination(d: Destination | null): void;
}

function sameDestination(a: LatLon, b: LatLon): boolean {
  return Math.abs(a.lat - b.lat) < 1e-6 && Math.abs(a.lon - b.lon) < 1e-6;
}

/** Caches road routes; falls back to the cached route for the same destination when routing fails. */
export function resolveRoute(result: RouteResult, to: Destination): ActiveRoute {
  if (result.engine === 'osrm') {
    saveCachedRoute(result, to);
    return { result, fromCache: false, savedAt: null };
  }
  if (result.reason && result.reason !== 'no_url') {
    const cached = loadCachedRoute();
    if (cached && sameDestination(cached.destination, to)) {
      return { result: cached.route, fromCache: true, savedAt: cached.savedAt };
    }
  }
  return { result, fromCache: false, savedAt: null };
}

export function useNavigation(opts: UseNavigationOptions): NavigationApi {
  const [store] = useState<NavStore>(() => createNavigationStore());
  const state = useSyncExternalStore(store.subscribe, store.getState, store.getState);
  const { origin, position, enabled } = opts;

  // Session on/off. Closing navigation aborts requests and clears the route and destination.
  useEffect(() => {
    if (!enabled) store.dispatch({ type: 'reset' });
  }, [enabled, store]);

  useEffect(() => {
    store.dispatch({ type: 'originSet', origin: origin ? { lat: origin.lat, lon: origin.lon } : null });
  }, [origin?.lat, origin?.lon, store]);

  useEffect(() => {
    if (!position || !enabled) return;
    store.dispatch({ type: 'positionUpdated', position: { lat: position.lat, lon: position.lon }, at: position.at });
  }, [position?.lat, position?.lon, position?.at, enabled, store]);

  const req: RouteRequest | null = state.request;
  useEffect(() => {
    if (!req) return;
    const ctrl = new AbortController();
    fetchRoute(req.from, req.to, { signal: ctrl.signal })
      .then((result) => {
        if (ctrl.signal.aborted) return;
        store.dispatch({ type: 'routeResolved', requestId: req.id, route: resolveRoute(result, req.to) });
      })
      .catch(() => {
        if (!ctrl.signal.aborted) store.dispatch({ type: 'routeFailed', requestId: req.id, reason: 'network' });
      });
    return () => ctrl.abort();
  }, [req, store]);

  const setDestination = useCallback(
    (d: Destination | null) => store.dispatch({ type: 'destinationSet', destination: d, at: Date.now() }),
    [store],
  );

  // Progress only exists for a real road route. An unavailable route has no line to measure against.
  const progress = useMemo(
    () => (state.route?.result.engine === 'osrm' ? routeProgressOf(state) : null),
    [state.route, state.position],
  );
  const etaSeconds = roadEtaSeconds(state);
  const route = state.route;
  const distanceIsRoad = !!route && route.result.engine === 'osrm' && !route.result.estimate;

  return {
    origin: state.origin,
    destination: state.destination,
    route,
    progress,
    rerouting: state.inFlight,
    offlineFallback: !!route?.fromCache,
    routeUnavailable: !!route && route.result.engine !== 'osrm',
    etaSeconds: etaSeconds === null ? null : Math.max(0, etaSeconds),
    distanceIsRoad,
    distanceM: progress ? progress.remainingM : route ? route.result.distanceM : null,
    setDestination,
  };
}
