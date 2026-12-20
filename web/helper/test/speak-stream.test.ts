import { describe, it, expect } from 'vitest';
import { pcm16ToFloat, splitPcm16, serverLang } from '../src/intake/speak';

describe('streamed PCM handling', () => {
  it('keeps a split sample across chunk boundaries, so no sample is lost or shifted', () => {
    const first = splitPcm16(null, new Uint8Array([1, 0, 2]));
    expect(Array.from(first.bytes)).toEqual([1, 0]);
    expect(Array.from(first.carry ?? [])).toEqual([2]);
    const second = splitPcm16(first.carry, new Uint8Array([0, 3, 0]));
    expect(Array.from(second.bytes)).toEqual([2, 0, 3, 0]);
    expect(second.carry).toBeNull();
  });

  it('converts little-endian 16-bit samples to floats in [-1, 1)', () => {
    const bytes = new Uint8Array([0x00, 0x80, 0xff, 0x7f, 0x00, 0x00]); // -32768, 32767, 0
    const f = pcm16ToFloat(bytes);
    expect(f[0]).toBe(-1);
    expect(f[1]).toBeCloseTo(32767 / 32768, 6);
    expect(f[2]).toBe(0);
  });

  it('maps the helper language to the server language, Tamil script never reaches a Tanglish code', () => {
    expect(serverLang('tg')).toBe('tanglish');
    expect(serverLang('ta')).toBe('ta');
    expect(serverLang('en')).toBe('en');
  });
});
