import { describe, it, expect } from 'vitest';
import { countKey, signKeys } from '../src/lib/handover';
import { translate } from '../src/i18n';

describe('handover card content', () => {
  it('maps tile ids and non-tile reasons to i18n keys', () => expect(signKeys(['T07', 'multiple', 'not_responsive', 'breathing'])).toEqual(['tile.T07', 'reason.multiple', 'reason.not_responsive', 'reason.breathing']));
  it('empty reasons = no listed signs', () => expect(signKeys([])).toEqual([]));
  it('count keys', () => { expect(countKey('one')).toBe('q1.one'); expect(countKey('unsure')).toBe('common.not_sure'); expect(countKey(undefined)).toBe('common.not_sure'); });
  it('every key used on the card exists in en and ta', () => {
    const keys = [...signKeys(['T01','T02','T03','T04','T05','T06','T07','T08','T09','T10','T11','multiple','not_responsive','breathing']), 'q1.one', 'q1.two', 'q1.three_plus', 'common.not_sure'];
    for (const k of keys) for (const l of ['en', 'ta'] as const) expect(translate(l, k), `${l}:${k}`).not.toBe(k);
  });
});
