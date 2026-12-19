// Route progress: how far is left along the polyline from the current position. Pure.
import { polylineLengthM, projectOntoPolyline, type LatLon, type LonLat } from './geodesy';

export interface RouteProgress {
  totalM: number;
  /** Metres still to travel along the polyline from the projection of the position. */
  remainingM: number;
  /** Metres already covered along the polyline. */
  alongM: number;
  /** Perpendicular distance from the position to the polyline. */
  offRouteM: number;
}

export function routeProgress(coords: readonly LonLat[], position: LatLon): RouteProgress | null {
  const proj = projectOntoPolyline(coords, position);
  if (!proj) return null;
  const totalM = polylineLengthM(coords);
  const alongM = Math.min(totalM, Math.max(0, proj.alongM));
  return { totalM, remainingM: totalM - alongM, alongM, offRouteM: proj.distanceM };
}
