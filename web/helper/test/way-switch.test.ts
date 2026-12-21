import { describe, expect, it } from 'vitest';
import { initialWorkflow, likelyWay, workflowReducer } from '../src/app/workflow';

describe('likely path and switching between the two outputs', () => {
  it('picks no-ambulance only when the bystander said self-transport; otherwise ambulance', () => {
    expect(likelyWay('self')).toBe('way2');
    expect(likelyWay('ambulance')).toBe('way1');
    expect(likelyWay('unsure')).toBe('way1');
    expect(likelyWay(null)).toBe('way1');
  });

  it('switches between way1 and way2 on the path screens and nowhere else', () => {
    let s = { ...initialWorkflow('en'), stage: 'assess' as const };
    s = workflowReducer(s, { type: 'CHOOSE_WAY', way: 'way1' });
    expect(s.stage).toBe('way1');
    s = workflowReducer(s, { type: 'SWITCH_WAY' });
    expect(s.stage).toBe('way2');
    expect(s.way).toBe('way2');
    s = workflowReducer(s, { type: 'SWITCH_WAY' });
    expect(s.stage).toBe('way1');
    const handover = { ...s, stage: 'handover' as const };
    expect(workflowReducer(handover, { type: 'SWITCH_WAY' }).stage).toBe('handover');
  });
});
