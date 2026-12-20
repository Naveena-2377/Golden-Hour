// Workflow reducer: entry, transport choice, Way 2 precondition, handover, close. Pure, no DOM.
import { describe, it, expect } from 'vitest';
import { initialWorkflow, navigationBlock, workflowReducer, type WorkflowState, type WorkflowAction } from '../src/app/workflow';

const INC = { id: 'case-1', createdAt: 1, datasetVersion: '2026.12.1', rulesVersion: '0.1-demo' };
const run = (s: WorkflowState, ...actions: WorkflowAction[]) => actions.reduce(workflowReducer, s);
const fresh = () => initialWorkflow('en');

describe('entry and capture', () => {
  it('Start creates the incident and moves to contact status', () => {
    const s = run(fresh(), { type: 'START', incident: INC });
    expect(s.stage).toBe('details');
    expect(s.incident).toEqual(INC);
    expect(s.record).toEqual(['incident_started']);
  });

  it('Start is ignored when an incident is already open', () => {
    const s = run(fresh(), { type: 'START', incident: INC }, { type: 'START', incident: { ...INC, id: 'other' } });
    expect(s.incident?.id).toBe('case-1');
  });

  it('Continue from details goes to the assessment; back returns to landing and drops the incident', () => {
    const s = run(fresh(), { type: 'START', incident: INC }, { type: 'CONTINUE_DETAILS' });
    expect(s.stage).toBe('assess');
    const back = run(fresh(), { type: 'START', incident: INC }, { type: 'BACK_TO_LANDING' });
    expect(back.stage).toBe('landing');
    expect(back.incident).toBeNull();
  });

  it('contact status is recorded as an event name only', () => {
    const s = run(fresh(), { type: 'SET_CONTACT', contact: 'reporting_for_other' });
    expect(s.contact).toBe('reporting_for_other');
    expect(s.record).toEqual(['contact:reporting_for_other']);
  });
});

describe('transport choice', () => {
  const atReferral = () => run(fresh(), { type: 'START', incident: INC }, { type: 'CONTINUE_DETAILS' });

  it('Way 1 goes to the ambulance step and records the choice', () => {
    const s = run(atReferral(), { type: 'CHOOSE_WAY', way: 'way1' });
    expect(s.stage).toBe('way1');
    expect(s.way).toBe('way1');
    expect(s.record).toContain('way_chosen:way1');
  });

  it('ambulance status is always user-reported, never EMS-confirmed', () => {
    const s = run(atReferral(), { type: 'CHOOSE_WAY', way: 'way1' }, { type: 'SET_AMBULANCE', status: 'on_the_way', at: 5 });
    expect(s.ambulance).toEqual({ status: 'on_the_way', source: 'user_reported', at: 5 });
  });

  it('a transport choice cannot be made from the landing or details stage', () => {
    const s = run(fresh(), { type: 'CHOOSE_WAY', way: 'way2' });
    expect(s.stage).toBe('landing');
    expect(s.way).toBeNull();
  });
});

describe('Way 2 precondition', () => {
  const setup = () => run(fresh(), { type: 'START', incident: INC }, { type: 'CONTINUE_DETAILS' }, { type: 'CHOOSE_WAY', way: 'way2' });

  it('navigation is blocked until EMS advice is recorded, and the block names the missing step', () => {
    const s = setup();
    expect(navigationBlock(s)).toBe('advice');
    const next = run(s, { type: 'SELECT_DESTINATION', hospitalId: 'H001' }, { type: 'CONFIRM_DESTINATION' }, { type: 'START_NAV' });
    expect(next.stage).toBe('way2');
    expect(next.record).not.toContain('navigation_started');
  });

  it('navigation is blocked until the destination is confirmed', () => {
    const s = run(setup(), { type: 'RECORD_ADVICE', advisor: 'ems_control', at: 9 }, { type: 'SELECT_DESTINATION', hospitalId: 'H001' });
    expect(navigationBlock(s)).toBe('destination');
    expect(run(s, { type: 'START_NAV' }).stage).toBe('way2');
  });

  it('after advice and confirmation, navigation starts and stops', () => {
    const ready = run(setup(), { type: 'RECORD_ADVICE', advisor: 'ems_control', at: 9 }, { type: 'SELECT_DESTINATION', hospitalId: 'H001' }, { type: 'CONFIRM_DESTINATION' });
    expect(navigationBlock(ready)).toBeNull();
    const nav = run(ready, { type: 'START_NAV' });
    expect(nav.stage).toBe('nav');
    expect(run(nav, { type: 'STOP_NAV' }).stage).toBe('way2');
  });

  it('changing the destination requires a new confirmation', () => {
    const ready = run(setup(), { type: 'RECORD_ADVICE', advisor: 'ems_control', at: 9 }, { type: 'SELECT_DESTINATION', hospitalId: 'H001' }, { type: 'CONFIRM_DESTINATION' }, { type: 'SELECT_DESTINATION', hospitalId: 'H002' });
    expect(navigationBlock(ready)).toBe('destination');
  });
});

describe('handover and close', () => {
  const toHandover = () => run(fresh(), { type: 'START', incident: INC }, { type: 'CONTINUE_DETAILS' }, { type: 'CHOOSE_WAY', way: 'way1' }, { type: 'OPEN_HANDOVER' });

  it('handover offers three views and defaults to the ambulance team', () => {
    const s = toHandover();
    expect(s.stage).toBe('handover');
    expect(s.handoverView).toBe('ambulance');
    expect(run(s, { type: 'SET_HANDOVER_VIEW', view: 'clinician' }).handoverView).toBe('clinician');
  });

  it('closing needs a reason; the record keeps every event', () => {
    const s = toHandover();
    expect(run(s, { type: 'OPEN_CLOSE' }, { type: 'CLOSE_INCIDENT', reason: '  ' }).stage).toBe('closing');
    const closed = run(s, { type: 'OPEN_CLOSE' }, { type: 'CLOSE_INCIDENT', reason: 'Handed over' });
    expect(closed.stage).toBe('closed');
    expect(closed.closeReason).toBe('Handed over');
    expect(closed.record.length).toBeGreaterThan(3);
    expect(closed.record).toContain('incident_closed:Handed over');
  });

  it('reset returns to a clean landing state', () => {
    const r = run(toHandover(), { type: 'RESET' });
    expect(r.stage).toBe('landing');
    expect(r.record).toEqual([]);
  });

  it('the event log never holds coordinates', () => {
    const s = run(toHandover(), { type: 'SET_AMBULANCE', status: 'arrived', at: 1 }, { type: 'RECORD_ADVICE', advisor: 'other', at: 2 });
    for (const e of s.record) expect(e).not.toMatch(/lat|lon|\d+\.\d{3,}/);
  });
});

describe('entrance or gate (handover driver view)', () => {
  const toHandover = () => run(fresh(), { type: 'START', incident: INC }, { type: 'CONTINUE_DETAILS' }, { type: 'CHOOSE_WAY', way: 'way1' }, { type: 'OPEN_HANDOVER' });

  it('starts empty, meaning not recorded', () => {
    expect(fresh().entrance).toBe('');
  });

  it('SET_ENTRANCE stores the text in state and does not write it to the event log', () => {
    const before = toHandover();
    const s = run(before, { type: 'SET_ENTRANCE', text: 'Gate 2, casualty entrance' });
    expect(s.entrance).toBe('Gate 2, casualty entrance');
    expect(s.record).toEqual(before.record);
    expect(s.record.join(' ')).not.toContain('Gate 2');
  });

  it('caps the entrance at 80 characters', () => {
    const s = run(toHandover(), { type: 'SET_ENTRANCE', text: 'x'.repeat(120) });
    expect(s.entrance).toHaveLength(80);
  });

  it('clearing the text returns to not recorded, and RESET clears it', () => {
    const set = run(toHandover(), { type: 'SET_ENTRANCE', text: 'Gate 1' });
    expect(run(set, { type: 'SET_ENTRANCE', text: '' }).entrance).toBe('');
    expect(run(set, { type: 'RESET' }).entrance).toBe('');
  });
});
