// First-aid card choice is rules only; the cards' text comes from the server's sourced library.
import { describe, it, expect } from 'vitest';
import { firstAidCardIds, FIRST_AID_MAX_CARDS } from '../src/intake/firstAid';

describe('first aid card rules', () => {
  it('not breathing gives the CPR card first', () => {
    expect(firstAidCardIds({ breathing: 'no', awake: 'no' } as never, {})[0]).toBe('fa_not_breathing_cpr');
  });
  it('unresponsive but breathing gives the recovery-position card', () => {
    expect(firstAidCardIds({ awake: 'no', breathing: 'yes' } as never, {})).toEqual(['fa_unconscious_breathing']);
  });
  it('heavy bleeding and a head hit give bleeding and spinal cards, capped at three', () => {
    const ids = firstAidCardIds({ signs: ['T01', 'T04'], awake: 'yes', breathing: 'yes' } as never,
      { head_impact: 'yes', fracture: 'yes', burn_area: 'small' });
    expect(ids).toContain('fa_severe_bleeding');
    expect(ids).toContain('fa_suspected_spinal_injury');
    expect(ids.length).toBeLessThanOrEqual(FIRST_AID_MAX_CARDS);
  });
  it('nothing reported gives no card (no guessing)', () => {
    expect(firstAidCardIds({ awake: 'yes', breathing: 'yes' } as never, {})).toEqual([]);
  });
});
