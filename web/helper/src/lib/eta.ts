// ETA label rules (DESIGN_SPEC section 6). A time is shown in red only when it is a road estimate.
// Anything else reads "ETA unavailable" in grey. A straight-line distance is never shown as an ETA.
export interface EtaInput { seconds: number | null | undefined; metres?: number | null; road?: boolean }

export function isRoadEta(e: EtaInput): boolean {
  const s = e.seconds;
  if (typeof s !== 'number' || !Number.isFinite(s) || s <= 0) return false;
  if (e.road === false) return false;                                  // routing said straight-line or mock
  return true;
}

export function etaMinutes(seconds: number): number { return Math.max(1, Math.round(seconds / 60)); }
