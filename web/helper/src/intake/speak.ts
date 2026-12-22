// Speaks a reply. Order: the streamed Sarvam voice (audio starts as it arrives), then the Sarvam WAV, then the phone's
// own voice. Every path that speaks is counted in window.__ghSpeech so a silent fallback shows up in tests.
import type { Lang } from '../i18n';
import { postSpeak, postSpeakStream } from './api';

const SPEECH_RATE_HZ = 24000;
const STREAM_IDLE_TIMEOUT_MS = 12000;

type Path = 'stream' | 'wav' | 'browser';
export interface SpeechStats { stream: number; wav: number; browser: number; lastFirstAudioMs?: number }
function count(path: Path): void {
  if (typeof window === 'undefined') return;
  const w = window as unknown as { __ghSpeech?: SpeechStats };
  w.__ghSpeech = w.__ghSpeech ?? { stream: 0, wav: 0, browser: 0 };
  w.__ghSpeech[path] += 1;
}

function recordFirstAudio(ms: number): void {
  const w = window as unknown as { __ghSpeech?: SpeechStats };
  if (w.__ghSpeech) w.__ghSpeech.lastFirstAudioMs = Math.round(ms);
}

let current: HTMLAudioElement | null = null;
let currentUrl: string | null = null;
let playing: AudioBufferSourceNode[] = [];
let ctx: AudioContext | null = null;
let activeAbort: AbortController | null = null;
let activeReader: ReadableStreamDefaultReader<Uint8Array> | null = null;
let requestId = 0;
// Audio requested ahead of time (the greeting, on app load). Used once, so the first words play at once.
const prefetched = new Map<string, Promise<Blob | null>>();

function audioCtor(): typeof AudioContext | undefined {
  if (typeof window === 'undefined') return undefined;
  return window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
}

/** Stops all local playback without touching the request counter. */
function stopPlayback(): void {
  for (const s of playing) { try { s.stop(); } catch { /* already ended */ } }
  playing = [];
  if (current) { current.pause(); current.src = ''; current = null; }
  if (currentUrl && typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
    try { URL.revokeObjectURL(currentUrl); } catch { /* ignore */ }
  }
  currentUrl = null;
  if (activeAbort) { activeAbort.abort(); activeAbort = null; }
  if (activeReader) { void activeReader.cancel().catch(() => undefined); activeReader = null; }
  if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
    try { window.speechSynthesis.cancel(); } catch { /* ignore */ }
  }
}

/** Stops speech now: scheduled audio, the browser voice, and any open stream. A reply still loading is dropped. */
export function stopSpeech(): void {
  requestId += 1;
  stopPlayback();
}

/** Call inside a user tap, so a phone lets the next reply start without waiting for another tap. */
export function unlockSpeech(): void {
  const AC = audioCtor();
  if (AC) {
    try {
      ctx = ctx ?? new AC();
      if (ctx.state === 'suspended') void ctx.resume().catch(() => undefined);
      // Play one silent sample inside the tap: some browsers only unlock audio after a real playback call.
      const silent = ctx.createBuffer(1, 1, SPEECH_RATE_HZ);
      const node = ctx.createBufferSource();
      node.buffer = silent;
      node.connect(ctx.destination);
      node.start(0);
    } catch { /* audio is optional */ }
  }
  if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
    try { if (window.speechSynthesis.paused) window.speechSynthesis.resume(); } catch { /* ignore */ }
  }
}

export function browserSpeak(text: string, lang: Lang): void {
  count('browser');
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return;
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  // Tamil script uses ta-IN. English and the Tanglish greeting (English words) use en-IN.
  u.lang = lang === 'ta' ? 'ta-IN' : 'en-IN';
  window.speechSynthesis.speak(u);
}

export function serverLang(lang: Lang): 'en' | 'ta' | 'tanglish' { return lang === 'tg' ? 'tanglish' : lang; }

const keyOf = (text: string, lang: Lang) => `${serverLang(lang)}|${text}`;

/** Starts fetching the speech for a fixed line so it can play without waiting. */
export function prefetchSpeech(text: string, lang: Lang): void {
  const key = keyOf(text, lang);
  if (!text.trim() || prefetched.has(key)) return;
  prefetched.set(key, postSpeak(text, serverLang(lang)));
}

/** Joins a carried odd byte with the next chunk and returns whole 16-bit samples plus any new leftover byte. */
export function splitPcm16(carry: Uint8Array | null, chunk: Uint8Array): { bytes: Uint8Array; carry: Uint8Array | null } {
  const joined = new Uint8Array((carry?.length ?? 0) + chunk.length);
  if (carry) joined.set(carry, 0);
  joined.set(chunk, carry?.length ?? 0);
  const even = joined.length - (joined.length % 2);
  return { bytes: joined.subarray(0, even), carry: even < joined.length ? joined.slice(even) : null };
}

/** 16-bit little-endian PCM bytes to float samples in [-1, 1). */
export function pcm16ToFloat(bytes: Uint8Array): Float32Array<ArrayBuffer> {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const out = new Float32Array(bytes.byteLength / 2) as Float32Array<ArrayBuffer>;
  for (let i = 0; i < out.length; i++) out[i] = view.getInt16(i * 2, true) / 0x8000;
  return out;
}

/** Plays the streamed reply as chunks arrive. Does not start a new request when this one was stopped. */
async function playStream(text: string, lang: Lang, id: number): Promise<'played' | 'empty' | 'cancelled'> {
  const AC = audioCtor();
  if (!AC) return 'empty';
  const started = performance.now();
  const ctl = new AbortController();
  if (activeAbort) activeAbort.abort();
  activeAbort = ctl;
  let watchdog: ReturnType<typeof setTimeout> | undefined;
  const armWatchdog = () => {
    if (watchdog !== undefined) clearTimeout(watchdog);
    watchdog = setTimeout(() => ctl.abort(), STREAM_IDLE_TIMEOUT_MS);
  };
  armWatchdog();
  try {
    const res = await postSpeakStream(text, serverLang(lang), ctl.signal);
    if (id !== requestId) return 'cancelled';
    if (!res || !res.body) return 'empty';
    ctx = ctx ?? new AC();
    // Not awaited: a context can stay suspended until the next tap, and the stream must not wait for it.
    if (ctx.state === 'suspended') void ctx.resume().catch(() => undefined);
    const reader = res.body.getReader();
    activeReader = reader;
    let carry: Uint8Array | null = null;
    let when = ctx.currentTime + 0.05;
    let scheduled = 0;
    try {
      for (;;) {
        armWatchdog();
        const { done, value } = await reader.read();
        if (id !== requestId) return scheduled > 0 ? 'played' : 'cancelled';
        if (done) break;
        const split = splitPcm16(carry, value);
        carry = split.carry;
        if (split.bytes.length === 0) continue;
        const samples = pcm16ToFloat(split.bytes);
        const buffer = ctx.createBuffer(1, samples.length, SPEECH_RATE_HZ);
        buffer.copyToChannel(samples, 0);
        const node = ctx.createBufferSource();
        node.buffer = buffer;
        node.connect(ctx.destination);
        when = Math.max(when, ctx.currentTime + 0.02);
        node.start(when);
        when += buffer.duration;
        playing.push(node);
        if (scheduled === 0) recordFirstAudio(performance.now() - started);
        scheduled += samples.length;
      }
    } catch {
      // The stream failed or timed out. Audio already played is kept; the caller does not replay the reply.
    } finally {
      if (activeReader === reader) activeReader = null;
      try { reader.releaseLock(); } catch { /* ignore */ }
    }
    if (id !== requestId) return scheduled > 0 ? 'played' : 'cancelled';
    return scheduled > 0 ? 'played' : 'empty';
  } finally {
    if (watchdog !== undefined) clearTimeout(watchdog);
    if (activeAbort === ctl) activeAbort = null;
  }
}

export async function speakReply(text: string, lang: Lang): Promise<void> {
  if (!text.trim()) return;
  stopSpeech();
  const id = requestId;
  const key = keyOf(text, lang);
  const pending = prefetched.get(key);
  prefetched.delete(key);
  let blob: Blob | null = null;
  if (pending) {
    try { blob = await pending; } catch { blob = null; }
    if (id !== requestId) return;
  }
  if (!blob) {
    const result = await playStream(text, lang, id);
    if (id !== requestId || result === 'cancelled') return;
    if (result === 'played') { count('stream'); return; }
    const ctl = new AbortController();
    activeAbort = ctl;
    try { blob = await postSpeak(text, serverLang(lang), ctl.signal); } catch { blob = null; }
    finally { if (activeAbort === ctl) activeAbort = null; }
    if (id !== requestId) return;
  }
  if (!blob || typeof Audio === 'undefined' || typeof URL.createObjectURL !== 'function') { browserSpeak(text, lang); return; }
  const url = URL.createObjectURL(blob);
  const audio = new Audio(url);
  current = audio;
  currentUrl = url;
  audio.onended = () => {
    if (current !== audio) return;
    current = null;
    if (currentUrl === url) {
      if (typeof URL.revokeObjectURL === 'function') { try { URL.revokeObjectURL(url); } catch { /* ignore */ } }
      currentUrl = null;
    }
  };
  try {
    await audio.play();
    if (id !== requestId) { audio.pause(); return; }
    count('wav');
  } catch {
    if (id !== requestId) return;
    browserSpeak(text, lang);
  }
}
