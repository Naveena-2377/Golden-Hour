// Route deviation: perpendicular distance from the route polyline and the reroute trigger. Pure.
import { projectOntoPolyline, type LatLon, type LonLat } from './geodesy';

/** A position further than this from the route polyline counts as off route. */
export const DEVIATION_THRESHOLD_M = 60;
/** Minimum gap between two reroute requests. */
export const REROUTE_MIN_INTERVAL_MS = 8_000;

/** Perpendicular distance (metres) from the position to the polyline, or null if there is no route. */
export function offRouteDistanceM(coords: readonly LonLat[], position: LatLon): number | null {
  const proj = projectOntoPolyline(coords, position);
  return proj ? proj.distanceM : null;
}

export function isDeviated(coords: readonly LonLat[], position: LatLon, thresholdM = DEVIATION_THRESHOLD_M): boolean {
  const d = offRouteDistanceM(coords, position);
  return d !== null && d > thresholdM;
}

/** True when a reroute may be requested now: no reroute in flight and the debounce interval has passed. */
export function mayReroute(lastRerouteAt: number | null, now: number, inFlight: boolean, minIntervalMs = REROUTE_MIN_INTERVAL_MS): boolean {
  if (inFlight) return false;
  return lastRerouteAt === null || now - lastRerouteAt >= minIntervalMs;
}
