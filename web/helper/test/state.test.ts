import { describe, it, expect } from 'vitest';
import { initState, reducer, type State, type Action } from '../src/app/state';

const run = (s: State, ...as: Action[]) => as.reduce(reducer, s);
const start = () => run(initState('en', 'c1'), { type: 'START', now: 1 });

describe('state machine', () => {
  it('Start goes to ASKING and begins locating in parallel', () => {
    const s = start();
    expect(s.screen).toBe('ASKING'); expect(s.loc.status).toBe('LOCATING');
  });
  it('2+ hurt or not sure stops at RESULT (Red) after one answer', () => {
    expect(run(start(), { type: 'ANSWER', key: 'casualties', value: 'two' }).screen).toBe('RESULT');
    expect(run(start(), { type: 'ANSWER', key: 'casualties', value: 'unsure' }).screen).toBe('RESULT');
  });
  it('longest path is Q1, Q2, Q4, Q5', () => {
    let s = start();
    s = run(s, { type: 'ANSWER', key: 'casualties', value: 'one' }); expect(s.screen).toBe('ASKING');
    s = run(s, { type: 'ANSWER', key: 'awake', value: 'yes' }); expect(s.screen).toBe('ASKING');
    s = run(s, { type: 'ANSWER', key: 'signs', value: [] }); expect(s.screen).toBe('ASKING');
    s = run(s, { type: 'ANSWER', key: 'canWalk', value: 'yes' }); expect(s.screen).toBe('RESULT');
  });
  it('Back clears the latest answer; from RESULT it returns to a question', () => {
    let s = run(start(), { type: 'ANSWER', key: 'casualties', value: 'one' }, { type: 'ANSWER', key: 'awake', value: 'no' });
    s = run(s, { type: 'BACK' });
    expect(s.answers).toEqual({ casualties: 'one' }); expect(s.screen).toBe('ASKING');
    s = run(s, { type: 'ANSWER', key: 'awake', value: 'no' }, { type: 'ANSWER', key: 'breathing', value: 'no' });
    expect(s.screen).toBe('RESULT');
    s = run(s, { type: 'BACK' });
    expect(s.screen).toBe('ASKING'); expect(s.answers.breathing).toBeUndefined(); expect(s.answers.awake).toBe('no');
  });
  it('Back on the first question returns HOME', () => {
    expect(run(start(), { type: 'BACK' }).screen).toBe('HOME');
  });
  it('language switch keeps answers and screen (FR-19)', () => {
    const s = run(start(), { type: 'ANSWER', key: 'casualties', value: 'one' });
    const t = run(s, { type: 'SET_LANG', lang: 'ta' });
    expect(t.lang).toBe('ta'); expect(t.answers).toEqual(s.answers); expect(t.screen).toBe(s.screen);
  });
  it('a late GPS error never overwrites a manual location', () => {
    const point = { id: 'P0420F', km: 42, dir: 'F', lat: 0, lon: 0, cands: [] } as const;
    const s = run(start(), { type: 'LOC_MANUAL', point: point as never }, { type: 'LOC_STATUS', status: 'DENIED' });
    expect(s.loc.status).toBe('MANUAL');
  });
  it('RESET starts a new case id and clears everything', () => {
    const s = run(start(), { type: 'ANSWER', key: 'casualties', value: 'two' }, { type: 'RESET', caseId: 'c2' });
    expect(s.screen).toBe('HOME'); expect(s.answers).toEqual({}); expect(s.caseId).toBe('c2');
  });
});
