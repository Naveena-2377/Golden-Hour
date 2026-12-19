// OWNER: M4. FR-16: handover card content, as translation keys + plain values (pure, testable).
import type { Answers } from 'engine';

/** Observed signs as i18n keys, e.g. ['tile.T07'] or ['reason.multiple']. Empty = none of the listed signs. */
export function signKeys(reasons: string[]): string[] {
  return reasons.map((r) => (/^T\d\d$/.test(r) ? `tile.${r}` : `reason.${r}`));
}
export function countKey(c: Answers['casualties']): string {
  return c === 'one' ? 'q1.one' : c === 'two' ? 'q1.two' : c === 'three_plus' ? 'q1.three_plus' : 'common.not_sure';
}
