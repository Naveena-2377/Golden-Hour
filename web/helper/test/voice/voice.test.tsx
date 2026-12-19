// @vitest-environment jsdom
// Voice level meter: smoothing (attack 60 ms, release 240 ms), mocked getUserMedia and AnalyserNode,
// denied permission, and release of the stream and AudioContext on stop and on unmount.
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, renderHook, cleanup, act, fireEvent } from '@testing-library/react';
import { smoothLevel, rmsOf, toUnitLevel, createMicMeter, useMicLevel, ATTACK_MS, RELEASE_MS, FFT_SIZE, type MeterDeps, type AudioContextLike, type MicStatus } from '../../src/voice/useMicLevel';
import { barScale, VoiceMicStage, FLAT_SCALE } from '../../src/voice/Waveform';
import { LangContext } from '../../src/i18n';
import { transcriptPillKey } from '../../src/voice/provider';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe('smoothing', () => {
  it('attack: one 60 ms step towards a louder level covers 1 - e^-1 (about 63%) of the gap', () => {
    expect(ATTACK_MS).toBe(60);
    expect(smoothLevel(0, 1, 60)).toBeCloseTo(1 - Math.exp(-1), 5);
  });
  it('release: one 240 ms step towards a quieter level covers 1 - e^-1 of the gap, so 37% remains', () => {
    expect(RELEASE_MS).toBe(240);
    expect(smoothLevel(1, 0, 240)).toBeCloseTo(Math.exp(-1), 5);
  });
  it('attacks faster than it releases over the same interval', () => {
    const up = smoothLevel(0, 1, 60) - 0;
    const down = 1 - smoothLevel(1, 0, 60);
    expect(up).toBeGreaterThan(down);
  });
  it('a zero or negative interval changes nothing', () => {
    expect(smoothLevel(0.4, 1, 0)).toBe(0.4);
  });
});

describe('level from samples', () => {
  it('RMS of a constant 0.5 signal is 0.5; empty input is 0', () => {
    expect(rmsOf(new Float32Array([0.5, -0.5, 0.5, -0.5]))).toBeCloseTo(0.5, 6);
    expect(rmsOf(new Float32Array(0))).toBe(0);
  });
  it('unit level is clamped to 0..1', () => {
    expect(toUnitLevel(0)).toBe(0);
    expect(toUnitLevel(10)).toBe(1);
  });
});

function fakeDeps(opts: { deny?: boolean; amplitude?: number } = {}) {
  const queue: (() => void)[] = [];
  let clock = 0;
  const trackStop = vi.fn();
  const stream = { getTracks: () => [{ stop: trackStop }] } as unknown as MediaStream;
  const connections: unknown[] = [];
  const close = vi.fn(async () => undefined);
  const analyser = {
    fftSize: 0,
    getFloatTimeDomainData: (a: Float32Array) => a.fill(opts.amplitude ?? 0.5),
  };
  const ctx: AudioContextLike = {
    createMediaStreamSource: () => ({ connect: (n: unknown) => connections.push(n) }),
    createAnalyser: () => analyser,
    close,
  };
  const createContext = vi.fn(() => ctx);
  const caf = vi.fn();
  const deps: MeterDeps = {
    getUserMedia: opts.deny ? vi.fn(async () => { throw new Error('NotAllowedError'); }) : vi.fn(async () => stream),
    createContext,
    raf: (cb) => { queue.push(cb); return queue.length; },
    caf,
    now: () => clock,
  };
  return {
    deps, trackStop, close, connections, analyser, createContext, caf, queue,
    advance: (ms: number) => { clock += ms; const q = queue.splice(0); q.forEach((cb) => cb()); },
  };
}

describe('createMicMeter', () => {
  it('requests audio only, uses fftSize 256, and never connects to the speakers', async () => {
    const f = fakeDeps();
    const updates: { level: number; status: MicStatus }[] = [];
    const m = createMicMeter(f.deps, (u) => updates.push(u));
    await m.start();
    expect((f.deps.getUserMedia as unknown as { mock: { calls: unknown[][] } }).mock.calls[0][0]).toEqual({ audio: true });
    expect(f.analyser.fftSize).toBe(FFT_SIZE);
    expect(f.connections).toEqual([f.analyser]);
    expect(updates.at(-1)?.status).toBe('live');
    m.stop();
  });

  it('the level rises with attack smoothing on each frame, not in one jump', async () => {
    const f = fakeDeps({ amplitude: 0.5 });          // rms 0.5 -> unit 1.0 (LEVEL_GAIN 3, clamped)
    const levels: number[] = [];
    const m = createMicMeter(f.deps, (u) => levels.push(u.level));
    await m.start();
    f.advance(60);                                    // one 60 ms attack step from 0
    expect(levels.at(-1)).toBeCloseTo(1 - Math.exp(-1), 5);
    f.advance(60);
    expect(levels.at(-1)).toBeGreaterThan(0.85);
    m.stop();
  });

  it('the level falls with release smoothing when the signal goes quiet', async () => {
    const f = fakeDeps({ amplitude: 0.5 });
    const levels: number[] = [];
    const m = createMicMeter(f.deps, (u) => levels.push(u.level));
    await m.start();
    f.advance(600);                                   // climb close to 1
    const peak = levels.at(-1)!;
    f.analyser.getFloatTimeDomainData = (a) => a.fill(0);
    f.advance(240);                                   // one 240 ms release step
    expect(levels.at(-1)).toBeCloseTo(peak * Math.exp(-1), 2);
    m.stop();
  });

  it('stop() releases the stream track, closes the AudioContext and cancels the frame loop', async () => {
    const f = fakeDeps();
    const m = createMicMeter(f.deps, () => undefined);
    await m.start();
    m.stop();
    expect(f.trackStop).toHaveBeenCalledTimes(1);
    expect(f.close).toHaveBeenCalledTimes(1);
    expect(f.caf).toHaveBeenCalled();
    m.stop();                                         // idempotent
    expect(f.close).toHaveBeenCalledTimes(1);
  });

  it('a denied permission reports denied, creates no AudioContext and keeps the bars flat', async () => {
    const f = fakeDeps({ deny: true });
    const updates: { level: number; status: MicStatus }[] = [];
    const m = createMicMeter(f.deps, (u) => updates.push(u));
    await m.start();
    expect(updates.at(-1)).toEqual({ level: 0, status: 'denied' });
    expect(f.createContext).not.toHaveBeenCalled();
  });
});

describe('useMicLevel cleanup', () => {
  it('releases the stream and closes the AudioContext on unmount', async () => {
    const f = fakeDeps();
    const frames = f.queue;
    vi.stubGlobal('requestAnimationFrame', (cb: () => void) => { frames.push(cb); return frames.length; });
    vi.stubGlobal('cancelAnimationFrame', vi.fn());
    Object.defineProperty(globalThis.navigator, 'mediaDevices', { configurable: true, value: { getUserMedia: f.deps.getUserMedia } });
    vi.stubGlobal('AudioContext', function FakeCtx() { return f.deps.createContext(); });
    const { result, unmount } = renderHook(() => useMicLevel(true));
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    expect(result.current.status).toBe('live');
    unmount();
    expect(f.trackStop).toHaveBeenCalled();
    expect(f.close).toHaveBeenCalled();
    Reflect.deleteProperty(globalThis.navigator, 'mediaDevices');
  });

  it('reports unsupported and does not ask for the microphone when the APIs are missing', () => {
    Reflect.deleteProperty(globalThis.navigator, 'mediaDevices');
    const { result } = renderHook(() => useMicLevel(true));
    expect(result.current.status).toBe('unsupported');
  });
});

describe('waveform and caption', () => {
  it('bars are flat when the mic is off and grow with the level when live', () => {
    expect(barScale(1, 1, false)).toBe(FLAT_SCALE);
    expect(barScale(0, 1, true)).toBe(FLAT_SCALE);
    expect(barScale(1, 1, true)).toBeCloseTo(1, 5);
  });

  it('the caption says the mic is off, and the bars are flat', () => {
    render(<LangContext.Provider value="en"><VoiceMicStage on={false} status="off" level={0} onToggle={() => undefined} /></LangContext.Provider>);
    expect(screen.getByTestId('voice-caption').textContent).toMatch(/Microphone is off/);
    expect(screen.getByTestId('voice-caption').getAttribute('data-status')).toBe('off');
    const bars = screen.getByTestId('wave-left').querySelectorAll('span');
    bars.forEach((b) => expect(b.style.transform).toBe(`scaleY(${FLAT_SCALE.toFixed(3)})`));
    expect(screen.getByTestId('wave-left').getAttribute('data-live')).toBe('false');
    expect(screen.getByTestId('voice-mic').getAttribute('aria-pressed')).toBe('false');
  });

  it('denied permission says so in words', () => {
    render(<LangContext.Provider value="en"><VoiceMicStage on={true} status="denied" level={0} onToggle={() => undefined} /></LangContext.Provider>);
    expect(screen.getByTestId('voice-caption').textContent).toMatch(/permission was denied/);
    expect(screen.getByTestId('voice-caption').getAttribute('data-status')).toBe('denied');
    screen.getByTestId('wave-right').querySelectorAll('span').forEach((b) => expect(b.style.transform).toBe(`scaleY(${FLAT_SCALE.toFixed(3)})`));
  });

  it('the mic button toggles through the caller', () => {
    const toggles: number[] = [];
    render(<LangContext.Provider value="en"><VoiceMicStage on={false} status="off" level={0} onToggle={() => toggles.push(1)} /></LangContext.Provider>);
    fireEvent.click(screen.getByTestId('voice-mic'));
    expect(toggles).toHaveLength(1);
  });

  it('the transcript pill reads MOCK VOICE while no voice provider is connected', () => {
    expect(transcriptPillKey(false)).toBe('voice.mockPill');
    expect(transcriptPillKey(true)).toBe('voice.live');
  });
});
