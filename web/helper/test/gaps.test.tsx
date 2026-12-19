// @vitest-environment jsdom
// Gap fixes from the screens report: observation revisions (workflow step 8, 17), destination instruction (step 18),
// ink (not red) for non-emergency choices, and the revision number visible on the Question screen.
import { describe, it, expect, afterEach, vi } from 'vitest';
import { render, screen, fireEvent, cleanup } from '@testing-library/react';
import { initialWorkflow, workflowReducer, type WorkflowState } from '../src/app/workflow';
import { LangContext } from '../src/i18n';
import { CallSimulationProvider } from '../src/components/CallSimulation';
import { QuestionScreen } from '../src/screens/Question';
import { CloseScreen } from '../src/screens/Close';
import { ReportScreen } from '../src/screens/Report';
import { RadioRow } from '../src/components/RadioRow';

afterEach(cleanup);

const base = (over: Partial<WorkflowState> = {}): WorkflowState => ({ ...initialWorkflow('en'), ...over });

describe('observation revisions (workflow step 8)', () => {
  it('the first answer is revision 1 and a correction from revision 1 is revision 2', () => {
    let s = base();
    s = workflowReducer(s, { type: 'OBS_SET', key: 'casualties', baseRevision: 0 });
    expect(s.revisions.casualties).toBe(1);
    s = workflowReducer(s, { type: 'OBS_SET', key: 'casualties', baseRevision: 1 });
    expect(s.revisions.casualties).toBe(2);
    expect(s.record).toEqual(['observation_revision:casualties:1', 'observation_revision:casualties:2']);
  });

  it('a stale revision is rejected and changes nothing', () => {
    let s = base();
    s = workflowReducer(s, { type: 'OBS_SET', key: 'awake', baseRevision: 0 });
    s = workflowReducer(s, { type: 'OBS_SET', key: 'awake', baseRevision: 1 });
    const stale = workflowReducer(s, { type: 'OBS_SET', key: 'awake', baseRevision: 1 });
    expect(stale).toBe(s);
    expect(stale.revisions.awake).toBe(2);
  });
});

describe('destination instruction (workflow step 18)', () => {
  const way1 = base({ stage: 'way1', destinationId: 'H001', destinationConfirmed: true });

  it('records who gave the instruction and when, and changes the destination', () => {
    const at = 1_700_000_000_000;
    const s = workflowReducer(way1, { type: 'OVERRIDE_DESTINATION', hospitalId: 'H002', advisor: 'ems_control', at });
    expect(s.destinationId).toBe('H002');
    expect(s.destinationConfirmed).toBe(false);
    expect(s.overrides).toEqual([{ hospitalId: 'H002', advisor: 'ems_control', at }]);
    expect(s.record).toContain('destination_overridden:ems_control');
  });

  it('is not possible before a destination was chosen (the first choice is the user own)', () => {
    const s = base({ stage: 'way1' });
    expect(workflowReducer(s, { type: 'OVERRIDE_DESTINATION', hospitalId: 'H002', advisor: 'professional', at: 1 })).toBe(s);
  });

  it('is not possible outside Way 1, and to the same hospital it does nothing', () => {
    const nav = base({ stage: 'nav', destinationId: 'H001' });
    expect(workflowReducer(nav, { type: 'OVERRIDE_DESTINATION', hospitalId: 'H002', advisor: 'other', at: 1 })).toBe(nav);
    expect(workflowReducer(way1, { type: 'OVERRIDE_DESTINATION', hospitalId: 'H001', advisor: 'other', at: 1 })).toBe(way1);
  });
});

function wrap(ui: React.ReactElement) {
  return render(<LangContext.Provider value="en"><CallSimulationProvider>{ui}</CallSimulationProvider></LangContext.Provider>);
}

describe('Question screen shows the revision and corrects through it', () => {
  it('shows Revision 2 and a correction passes the revision it saw', () => {
    const onAnswer = vi.fn();
    wrap(<QuestionScreen q="Q2" n={2} onAnswer={onAnswer} onBack={() => undefined}
      answers={{ casualties: 'one', awake: 'yes' }} revisions={{ casualties: 1, awake: 2 }} />);
    expect(screen.getByTestId('rev-awake').textContent).toBe('Revision 2');
    fireEvent.click(screen.getByTestId('correct-awake'));
    fireEvent.click(screen.getByTestId('correct-awake-no'));
    expect(onAnswer).toHaveBeenCalledWith('awake', 'no', 'Q2', 2);
  });

  it('cancel keeps the answer and does not call the handler', () => {
    const onAnswer = vi.fn();
    wrap(<QuestionScreen q="Q2" n={2} onAnswer={onAnswer} onBack={() => undefined} answers={{ awake: 'yes' }} revisions={{ awake: 1 }} />);
    fireEvent.click(screen.getByTestId('correct-awake'));
    fireEvent.click(screen.getByTestId('correct-cancel-awake'));
    expect(onAnswer).not.toHaveBeenCalled();
    expect(screen.getByTestId('correct-awake')).toBeTruthy();
  });
});

describe('colour: red is for emergency choices only', () => {
  it('a non-emergency radio uses the ink variant, not red', () => {
    wrap(<RadioRow tone="ink" label="Route" selected onSelect={() => undefined} testId="r" />);
    expect(screen.getByTestId('r').className).toContain('gh-radio--ink');
    wrap(<RadioRow label="Contact" selected onSelect={() => undefined} testId="c" />);
    expect(screen.getByTestId('c').className).not.toContain('gh-radio--ink');
  });

  it('the Close reasons use ink; Report start is an ink pill', () => {
    wrap(<CloseScreen onBack={() => undefined} onClose={() => undefined} />);
    expect(screen.getByTestId('close-close.r1').className).toContain('gh-radio--ink');
    cleanup();
    wrap(<ReportScreen wf={base()} onStart={() => undefined} onResume={() => undefined} />);
    expect(screen.getByTestId('report-start').className).toContain('gh-pill--ink');
    expect(screen.getByTestId('report-start').className).not.toContain('gh-pill--red');
  });
});
