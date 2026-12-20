// Intake mapping: the server's validated turn becomes engine answers and facts; audio is 16 kHz PCM16.
import { describe, it, expect } from 'vitest';
import { engineUpdates, knownFor, mergeSigns, situationFacts } from '../src/intake/mapping';
import { downsampleTo16k, floatToPcm16 } from '../src/intake/pcm';
import { INTAKE_PLAN } from '../src/intake/plan';

describe('turn mapping', () => {
  const extracted = [
    { id: 'casualties', value: 'two', from_text: 'two people' },
    { id: 'head_impact', value: 'yes', from_text: 'hit his head' },
    { id: 'signs', value: 'T01', from_text: 'bleeding' },
  ];
  it('engine fields come only from the four engine questions', () => {
    expect(engineUpdates(extracted)).toEqual([{ key: 'casualties', value: 'two' }]);
  });
  it('situation facts exclude engine fields and signs', () => {
    expect(situationFacts(extracted)).toEqual({ head_impact: 'yes' });
  });
  it('signs merge without duplicates, in tile order', () => {
    expect(mergeSigns(['T04', 'T01'], ['T01', 'T03'])).toEqual(['T01', 'T03', 'T04']);
    expect(mergeSigns(undefined, ['T02'])).toEqual(['T02']);
  });
  it('the server only sees engine answers, signs and facts', () => {
    const known = knownFor({ casualties: 'one', awake: 'no', signs: ['T03'] } as never, { head_impact: 'no' });
    expect(known).toEqual({ head_impact: 'no', casualties: 'one', awake: 'no', signs: ['T03'] });
  });
  it('the plan has the tiles the engine expects', () => {
    expect(Object.keys(INTAKE_PLAN.tiles)).toHaveLength(11);
    expect(INTAKE_PLAN.engine_questions.signs.options).toContain('T11');
  });
});

describe('audio for speech-to-text', () => {
  it('downsamples 48 kHz to 16 kHz by a factor of three', () => {
    const input = new Float32Array(4800).fill(0.5);
    expect(downsampleTo16k(input, 48000).length).toBe(1600);
  });
  it('converts floats to signed 16-bit, clipped', () => {
    expect(Array.from(floatToPcm16(new Float32Array([0, 1, -1, 2])))).toEqual([0, 32767, -32768, 32767]);
  });
});
