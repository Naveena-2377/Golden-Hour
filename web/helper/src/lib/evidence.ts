// Evidence labels (workflow section 7, DESIGN_SPEC section 6). Keys map to i18n v2 strings.
// Never use "live", "on duty" or "available now" in these labels.
import type { PackHospital } from 'engine';

export type EvidenceKey = 'documented' | 'provisional' | 'unknown' | 'conflicting' | 'demo';

/**
 * designated_not_verified: listed as an emergency facility in a source, but coordinates and details are unchecked.
 * It is shown as provisional, never as documented-and-verified.
 */
export function evidenceForVerification(v: string | undefined): EvidenceKey {
  if (v === 'verified_recent') return 'documented';
  if (v === 'designated_not_verified') return 'provisional';
  return 'unknown';
}

/** Hospital capability claims, in the order the spec lists them. Shown only when the source documents them. */
export interface Claim { key: 'trauma' | 'specialists' | 'fastest'; labelKey: string }
export const CLAIMS: Claim[] = [
  { key: 'trauma', labelKey: 'claim.trauma' },
  { key: 'specialists', labelKey: 'claim.specialists' },
  { key: 'fastest', labelKey: 'claim.fastest' },
];

/**
 * "Emergency hospital" is shown only when the pack records the designation as true.
 * False, null and missing values show nothing, so the label never claims a designation the data does not support.
 */
export function showsEmergencyLabel(h: { is_emergency?: boolean | null }): boolean {
  return h.is_emergency === true;
}

/** The pack records designation (is_emergency) and level, but no capability claims. Only those two are documented. */
export function documentedFacts(h: PackHospital): string[] {
  const out: string[] = [];
  if (h.is_emergency) out.push('fact.designated');
  if (h.level) out.push('fact.level');
  return out;
}
