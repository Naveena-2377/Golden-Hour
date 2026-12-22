// Segments for long speech: the cut point is the quietest part of the last few seconds, so words are not split.
import { describe, it, expect } from 'vitest';
import { quietCut, SEGMENT_SECONDS } from '../src/intake/pcm';

describe('quietCut', () => {
  it('cuts in the quiet gap, not in the middle of speech', () => {
    const rate = 1000;                                   // 1 kHz keeps the test small
    const samples = new Float32Array(SEGMENT_SECONDS * rate);
    samples.fill(0.5);                                   // loud speech everywhere
    const gapStart = 18 * rate, gapEnd = 19 * rate;     // a silent gap 2 to 1 s before the end
    samples.fill(0, gapStart, gapEnd);
    const cut = quietCut(samples, rate);
    expect(cut).toBeGreaterThanOrEqual(gapStart);
    expect(cut).toBeLessThanOrEqual(gapEnd + 300);
  });

  it('never cuts before the search window', () => {
    const rate = 1000;
    const samples = new Float32Array(SEGMENT_SECONDS * rate).fill(0.5);
    const cut = quietCut(samples, rate);
    expect(cut).toBeGreaterThanOrEqual(samples.length - 3 * rate);
    expect(cut).toBeLessThanOrEqual(samples.length);
  });
});
