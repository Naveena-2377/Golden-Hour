// ETA label rules (DESIGN_SPEC section 6; workflow step 22).
// Red is only for a road estimate from the routing service: `road: true` is set by the caller only for output of the
// routing engine "osrm". Times computed from the offline pack (the transport-candidate selection) are estimates, not road
// routes: they show in neutral grey with "Estimate from pack, not live routing". A missing time reads "ETA unavailable".
// A straight-line distance is never shown as an ETA.
export interface EtaInput { seconds: number | null | undefined; metres?: number | null; road?: boolean }

export function hasSeconds(s: number | null | undefined): s is number {
  return typeof s === 'number' && Number.isFinite(s) && s > 0;
}

/** True only for a routing-service road estimate (red). Pack-derived and straight-line values are never road. */
export function isRoadEta(e: EtaInput): boolean {
  return e.road === true && hasSeconds(e.seconds);
}

/** True for a time that comes from the pack (grey estimate). */
export function isPackEta(e: EtaInput): boolean {
  return e.road !== true && hasSeconds(e.seconds);
}

export function etaMinutes(seconds: number): number { return Math.max(1, Math.round(seconds / 60)); }
