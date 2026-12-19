// Evidence labels (workflow section 7, DESIGN_SPEC section 6). Keys map to i18n v2 strings.
// Never use "live", "on duty" or "available now" in these labels.
import type { PackHospital } from 'engine';

export type EvidenceKey = 'documented' | 'unknown' | 'conflicting' | 'demo';

/** The sample pack is marked demo + synthetic. Every hospital on it carries the demo label. */
export function evidenceForVerification(v: string | undefined): EvidenceKey {
  return v === 'designated_not_verified' || v === 'verified_recent' ? 'documented' : 'unknown';
}

/** Hospital capability claims, in the order the spec lists them. Shown only when the source documents them. */
export interface Claim { key: 'trauma' | 'specialists' | 'fastest'; labelKey: string }
export const CLAIMS: Claim[] = [
  { key: 'trauma', labelKey: 'claim.trauma' },
  { key: 'specialists', labelKey: 'claim.specialists' },
  { key: 'fastest', labelKey: 'claim.fastest' },
];

/** The pack records designation (is_emergency) and level, but no capability claims. Only those two are documented. */
export function documentedFacts(h: PackHospital): string[] {
  const out: string[] = [];
  if (h.is_emergency) out.push('fact.designated');
  if (h.level) out.push('fact.level');
  return out;
}
