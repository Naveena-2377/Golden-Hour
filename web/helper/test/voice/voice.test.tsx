// @vitest-environment jsdom
// Voice: level meter (smoothing, denied permission, release of the stream and AudioContext), speech recognition
// (en-IN / ta-IN, interim and final text, denied and unsupported), the status pill, and the Question screen behaviour
// (live transcript, photo count, answer buttons still the source of truth). Browser APIs are faked; no microphone is used.
import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, renderHook, cleanup, act, fireEvent } from '@testing-library/react';
import { smoothLevel, rmsOf, toUnitLevel, createMicMeter, useMicLevel, ATTACK_MS, RELEASE_MS, FFT_SIZE, type MeterDeps, type AudioContextLike, type MicStatus } from '../../src/voice/useMicLevel';
import { barScale, VoiceMicStage, FLAT_SCALE } from '../../src/voice/Waveform';
import { speechLangFor, recognitionCtor, finalTextOf, interimTextOf, joinText, isDeniedError, isQuietError, useSpeech, type RecognitionLike, type SpeechEventLike } from '../../src/voice/speech';
import { LangContext } from '../../src/i18n';
import { transcriptPillKey, voiceStatusOf } from '../../src/voice/provider';
import { QuestionScreen } from '../../src/screens/Question';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); Reflect.deleteProperty(globalThis.navigator, 'mediaDevices'); });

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
});

describe('status pill', () => {
  it('is derived from the speech state: listening, unavailable, or off', () => {
    expect(voiceStatusOf({ supported: true, listening: true, denied: false })).toBe('listening');
    expect(voiceStatusOf({ supported: true, listening: false, denied: false })).toBe('off');
    expect(voiceStatusOf({ supported: false, listening: false, denied: false })).toBe('unavailable');
    expect(voiceStatusOf({ supported: true, listening: false, denied: true })).toBe('unavailable');
  });

  it('maps each status to its i18n key', () => {
    expect(transcriptPillKey('listening')).toBe('voice.live');
    expect(transcriptPillKey('unavailable')).toBe('voice.unavailable');
    expect(transcriptPillKey('off')).toBe('voice.off');
    expect(transcriptPillKey()).toBe('voice.off');
  });
});

// ---- speech recognition -------------------------------------------------------------------------------------------

class FakeRec implements RecognitionLike {
  static instances: FakeRec[] = [];
  lang = '';
  continuous = false;
  interimResults = false;
  maxAlternatives = 1;
  onresult: RecognitionLike['onresult'] = null;
  onerror: RecognitionLike['onerror'] = null;
  onend: RecognitionLike['onend'] = null;
  started = 0; stopped = 0; aborted = 0;
  constructor() { FakeRec.instances.push(this); }
  start() { this.started++; }
  stop() { this.stopped++; }
  abort() { this.aborted++; }
  emit(items: { text: string; final: boolean }[], resultIndex = 0) {
    const results = items.map((r) => ({ isFinal: r.final, length: 1, 0: { transcript: r.text } }));
    const ev = { resultIndex, results: Object.assign(results, { length: results.length }) } as unknown as SpeechEventLike;
    this.onresult?.(ev);
  }
}

function stubSpeech() {
  FakeRec.instances = [];
  vi.stubGlobal('SpeechRecognition', FakeRec);
}

describe('speech helpers', () => {
  it('uses en-IN for English and ta-IN for Tamil and Tanglish', () => {
    expect(speechLangFor('en')).toBe('en-IN');
    expect(speechLangFor('ta')).toBe('ta-IN');
    expect(speechLangFor('tg')).toBe('ta-IN');
  });

  it('prefers the standard constructor and falls back to the webkit one; null when neither exists', () => {
    const std = function Std() {} as unknown as new () => RecognitionLike;
    const wk = function Wk() {} as unknown as new () => RecognitionLike;
    expect(recognitionCtor({ SpeechRecognition: std, webkitSpeechRecognition: wk })).toBe(std);
    expect(recognitionCtor({ webkitSpeechRecognition: wk })).toBe(wk);
    expect(recognitionCtor({})).toBeNull();
  });

  it('separates final text from interim text, from resultIndex on', () => {
    const ev = {
      resultIndex: 1,
      results: Object.assign([
        { isFinal: true, length: 1, 0: { transcript: 'old ' } },
        { isFinal: true, length: 1, 0: { transcript: 'hello ' } },
        { isFinal: false, length: 1, 0: { transcript: 'wor' } },
      ], { length: 3 }),
    } as unknown as SpeechEventLike;
    expect(finalTextOf(ev)).toBe('hello');
    expect(interimTextOf(ev)).toBe('wor');
    expect(joinText('a', '')).toBe('a');
    expect(joinText('a', 'b')).toBe('a b');
  });

  it('classifies denied and quiet errors', () => {
    expect(isDeniedError('not-allowed')).toBe(true);
    expect(isDeniedError('service-not-allowed')).toBe(true);
    expect(isDeniedError('network')).toBe(false);
    expect(isQuietError('no-speech')).toBe(true);
    expect(isQuietError('aborted')).toBe(true);
  });
});

describe('useSpeech', () => {
  it('reports unsupported when the browser has no speech recognition', () => {
    vi.stubGlobal('SpeechRecognition', undefined);
    vi.stubGlobal('webkitSpeechRecognition', undefined);
    const { result } = renderHook(() => useSpeech('en'));
    expect(result.current.supported).toBe(false);
    act(() => result.current.start());
    expect(result.current.listening).toBe(false);
  });

  it('starts with the language for the UI, and builds the transcript from interim then final text', () => {
    stubSpeech();
    const { result } = renderHook(() => useSpeech('ta'));
    expect(result.current.supported).toBe(true);
    act(() => result.current.start());
    const rec = FakeRec.instances[0];
    expect(rec.lang).toBe('ta-IN');
    expect(rec.interimResults).toBe(true);
    expect(result.current.listening).toBe(true);
    act(() => rec.emit([{ text: 'enn', final: false }]));
    expect(result.current.transcript).toBe('enn');
    act(() => rec.emit([{ text: 'enn vayathu', final: true }, { text: 'kaalai', final: false }], 0));
    expect(result.current.finalText).toBe('enn vayathu');
    expect(result.current.transcript).toBe('enn vayathu kaalai');
  });

  it('a refused permission sets denied and an unexpected error is kept as error', () => {
    stubSpeech();
    const { result } = renderHook(() => useSpeech('en'));
    act(() => result.current.start());
    act(() => FakeRec.instances[0].onerror?.({ error: 'network' }));
    expect(result.current.error).toBe('network');
    act(() => FakeRec.instances[0].onerror?.({ error: 'not-allowed' }));
    expect(result.current.denied).toBe(true);
  });

  it('stop ends listening and clear empties the transcript; a new session can start afterwards', () => {
    stubSpeech();
    const { result } = renderHook(() => useSpeech('en'));
    act(() => result.current.start());
    act(() => FakeRec.instances[0].emit([{ text: 'fever', final: true }]));
    act(() => result.current.stop());
    expect(FakeRec.instances[0].stopped).toBe(1);
    expect(result.current.listening).toBe(false);
    act(() => FakeRec.instances[0].onend?.());
    act(() => result.current.clear());
    expect(result.current.transcript).toBe('');
    act(() => result.current.start());
    expect(FakeRec.instances).toHaveLength(2);
    expect(result.current.listening).toBe(true);
  });

  it('unmount aborts the running session', () => {
    stubSpeech();
    const { result, unmount } = renderHook(() => useSpeech('en'));
    act(() => result.current.start());
    unmount();
    expect(FakeRec.instances[0].aborted).toBe(1);
  });
});

// ---- Question screen ----------------------------------------------------------------------------------------------

function renderQuestion(q: 'Q1' | 'Q2' = 'Q1', onAnswer = vi.fn()) {
  render(
    <LangContext.Provider value="en">
      <QuestionScreen q={q} n={1} onAnswer={onAnswer} onBack={() => undefined} />
    </LangContext.Provider>,
  );
  return onAnswer;
}

function stubMicAvailable() {
  Object.defineProperty(globalThis.navigator, 'mediaDevices', { configurable: true, value: { getUserMedia: () => new Promise(() => undefined) } });
  vi.stubGlobal('AudioContext', function FakeCtx() { return { createMediaStreamSource: () => ({ connect: () => undefined }), createAnalyser: () => ({ fftSize: 0, getFloatTimeDomainData: () => undefined }), close: async () => undefined }; });
}

describe('Question voice panel', () => {
  it('without speech recognition: shows the unavailable text and the answer buttons still work', () => {
    vi.stubGlobal('SpeechRecognition', undefined);
    vi.stubGlobal('webkitSpeechRecognition', undefined);
    const onAnswer = renderQuestion('Q1');
    expect(screen.getByTestId('voice-status-pill').textContent).toBe('Unavailable');
    expect(screen.getByTestId('voice-unavailable').textContent).toMatch(/not available in this browser/);
    expect(screen.queryByText('Live')).toBeNull();
    fireEvent.click(screen.getByTestId('answer-one'));
    expect(onAnswer).toHaveBeenCalledWith('casualties', 'one', 'Q1');
  });

  it('the static question title is no longer shown as the transcript', () => {
    vi.stubGlobal('SpeechRecognition', undefined);
    renderQuestion('Q1');
    expect(screen.queryByTestId('voice-quote')).toBeNull();
    expect(screen.getByTestId('voice-transcript').textContent).toMatch(/Waiting for your answer/);
  });

  it('while listening: the red Live pill shows, and the transcript shows interim and final text', () => {
    stubSpeech();
    stubMicAvailable();
    renderQuestion('Q2');
    expect(screen.getByTestId('voice-status-pill').textContent).toBe('Off');
    fireEvent.click(screen.getByTestId('voice-mic'));
    const pill = screen.getByTestId('voice-status-pill');
    expect(pill.textContent).toBe('Live');
    expect(pill.className).toContain('gh-chip--red');
    act(() => FakeRec.instances[0].emit([{ text: 'yes he is', final: true }, { text: 'breath', final: false }], 0));
    expect(screen.getByTestId('voice-transcript').textContent).toBe('yes he is breath');
    fireEvent.click(screen.getByTestId('voice-stop'));
    expect(screen.getByTestId('voice-status-pill').className).not.toContain('gh-chip--red');
  });

  it('speech never fills an answer: only the buttons call onAnswer', () => {
    stubSpeech();
    stubMicAvailable();
    const onAnswer = renderQuestion('Q2');
    fireEvent.click(screen.getByTestId('voice-mic'));
    act(() => FakeRec.instances[0].emit([{ text: 'yes', final: true }]));
    expect(onAnswer).not.toHaveBeenCalled();
    fireEvent.click(screen.getByTestId('answer-no'));
    expect(onAnswer).toHaveBeenCalledWith('awake', 'no', 'Q2');
  });

  it('the photo quick action is enabled and records only the count of attached photos', () => {
    vi.stubGlobal('SpeechRecognition', undefined);
    renderQuestion('Q1');
    const button = screen.getByTestId('quick-photo') as HTMLButtonElement;
    expect(button.disabled).toBe(false);
    expect(screen.getByTestId('photo-count').textContent).toBe('Attach a picture');
    const input = screen.getByTestId('photo-input') as HTMLInputElement;
    expect(input.type).toBe('file');
    expect(input.accept).toBe('image/*');
    expect(input.getAttribute('capture')).toBe('environment');
    const a = new File(['x'], 'a.jpg', { type: 'image/jpeg' });
    const b = new File(['y'], 'b.jpg', { type: 'image/jpeg' });
    fireEvent.change(input, { target: { files: [a, b] } });
    expect(screen.getByTestId('photo-count').textContent).toBe('2 attached');
  });
});
