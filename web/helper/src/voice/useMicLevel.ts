// Live microphone level for the voice screen (DESIGN_SPEC sections 5 and 8).
// Level only: getUserMedia -> AnalyserNode -> RMS per frame, smoothed with attack 60 ms and release 240 ms.
// No audio is recorded, stored or sent by this module. The AudioContext is not connected to the speakers.
// The stream and the AudioContext are released on stop(), which the hook calls on unmount.
import { useEffect, useState } from 'react';

export const ATTACK_MS = 60;
export const RELEASE_MS = 240;
export const FFT_SIZE = 256;
/** RMS of speech is typically 0.05 to 0.3. This gain maps normal speech to the upper part of the 0..1 range. */
export const LEVEL_GAIN = 3;

export type MicStatus = 'off' | 'requesting' | 'live' | 'denied' | 'unsupported';

/** One smoothing step. Rising towards a louder target uses the attack constant, falling uses the release constant. */
export function smoothLevel(prev: number, target: number, dtMs: number): number {
  if (!(dtMs > 0)) return prev;
  const tau = target > prev ? ATTACK_MS : RELEASE_MS;
  return prev + (target - prev) * (1 - Math.exp(-dtMs / tau));
}

/** Root mean square of time-domain samples (each in -1..1). */
export function rmsOf(samples: ArrayLike<number>): number {
  if (samples.length === 0) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return Math.sqrt(sum / samples.length);
}

/** RMS to a 0..1 display level. */
export function toUnitLevel(rms: number): number {
  return Math.min(1, Math.max(0, rms * LEVEL_GAIN));
}

export interface AnalyserLike { fftSize: number; getFloatTimeDomainData(a: Float32Array): void }
export interface AudioSourceLike { connect(n: AnalyserLike): void; disconnect?(): void }
export interface AudioContextLike {
  createMediaStreamSource(s: MediaStream): AudioSourceLike;
  createAnalyser(): AnalyserLike;
  close(): Promise<void>;
}
export interface MeterDeps {
  getUserMedia: (c: MediaStreamConstraints) => Promise<MediaStream>;
  createContext: () => AudioContextLike;
  raf: (cb: () => void) => number;
  caf: (id: number) => void;
  now: () => number;
}
export interface MicMeter { start(): Promise<void>; stop(): void }
export interface MeterUpdate { level: number; status: MicStatus }

/**
 * Creates a meter with injected browser APIs (so it can be tested without a microphone).
 * start() asks for the microphone; stop() releases every track, closes the AudioContext and cancels the frame loop.
 */
export function createMicMeter(deps: MeterDeps, onUpdate: (u: MeterUpdate) => void): MicMeter {
  let stopped = false;
  let stream: MediaStream | null = null;
  let ctx: AudioContextLike | null = null;
  let frame = 0;
  let level = 0;
  let last = 0;

  const releaseAll = () => {
    if (frame) deps.caf(frame);
    frame = 0;
    stream?.getTracks().forEach((tr) => tr.stop());
    stream = null;
    if (ctx) void ctx.close().catch(() => undefined);
    ctx = null;
  };

  return {
    async start() {
      onUpdate({ level: 0, status: 'requesting' });
      let s: MediaStream;
      try {
        s = await deps.getUserMedia({ audio: true });
      } catch {
        if (!stopped) onUpdate({ level: 0, status: 'denied' });
        return;
      }
      if (stopped) { s.getTracks().forEach((tr) => tr.stop()); return; }
      stream = s;
      const c = deps.createContext();
      ctx = c;
      const analyser = c.createAnalyser();
      analyser.fftSize = FFT_SIZE;
      c.createMediaStreamSource(s).connect(analyser);     // no connection to the destination: nothing is played back
      const buf = new Float32Array(analyser.fftSize);
      last = deps.now();
      const tick = () => {
        analyser.getFloatTimeDomainData(buf);
        const t = deps.now();
        level = smoothLevel(level, toUnitLevel(rmsOf(buf)), t - last);
        last = t;
        onUpdate({ level, status: 'live' });
        frame = deps.raf(tick);
      };
      onUpdate({ level: 0, status: 'live' });
      frame = deps.raf(tick);
    },
    stop() {
      if (stopped) return;
      stopped = true;
      releaseAll();
      level = 0;
      onUpdate({ level: 0, status: 'off' });
    },
  };
}

function browserDeps(): MeterDeps | null {
  const md = typeof navigator !== 'undefined' ? navigator.mediaDevices : undefined;
  if (!md?.getUserMedia) return null;
  const Ctor = (typeof window !== 'undefined' ? (window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext) : undefined);
  if (!Ctor) return null;
  return {
    getUserMedia: (c) => md.getUserMedia(c),
    createContext: () => new Ctor() as unknown as AudioContextLike,
    raf: (cb) => requestAnimationFrame(cb),
    caf: (id) => cancelAnimationFrame(id),
    now: () => performance.now(),
  };
}

/** The mic is requested only while `enabled` is true. Turning it off, or unmounting, releases the microphone. */
export function useMicLevel(enabled: boolean): { level: number; status: MicStatus } {
  const [state, setState] = useState<{ level: number; status: MicStatus }>({ level: 0, status: 'off' });
  useEffect(() => {
    if (!enabled) { setState({ level: 0, status: 'off' }); return; }
    const deps = browserDeps();
    if (!deps) { setState({ level: 0, status: 'unsupported' }); return; }
    const meter = createMicMeter(deps, (u) => setState(u));
    void meter.start();
    return () => meter.stop();
  }, [enabled]);
  return state;
}
