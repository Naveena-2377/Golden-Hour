// Speaks a reply. Order: the streamed Sarvam voice (audio starts as it arrives), then the Sarvam WAV, then the phone's
// own voice. Every path that speaks is counted in window.__ghSpeech so a silent fallback shows up in tests.
import type { Lang } from '../i18n';
import { postSpeak, postSpeakStream } from './api';

export const SPEECH_RATE_HZ = 24000;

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
let playing: AudioBufferSourceNode[] = [];
let ctx: AudioContext | null = null;
// Audio requested ahead of time (the greeting, on app load). Used once, so the first words play at once.
const prefetched = new Map<string, Promise<Blob | null>>();

export function browserSpeak(text: string, lang: Lang): void {
  count('browser');
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return;
  window.speechSynthesis.cancel();
  const u = new SpeechSynthesisUtterance(text);
  u.lang = lang === 'en' ? 'en-IN' : 'ta-IN';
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

function stopStreaming(): void {
  for (const s of playing) { try { s.stop(); } catch { /* already ended */ } }
  playing = [];
}

/** Plays the streamed reply as chunks arrive. Resolves true once at least one chunk was scheduled. */
async function playStream(text: string, lang: Lang): Promise<boolean> {
  const AC = typeof window !== 'undefined' ? (window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext) : undefined;
  if (!AC) return false;
  const started = performance.now();
  const res = await postSpeakStream(text, serverLang(lang));
  if (!res || !res.body) return false;
  stopStreaming();
  current?.pause();
  ctx = ctx ?? new AC();
  // Not awaited: a context can stay suspended until the next tap, and the stream must not wait for it.
  if (ctx.state === 'suspended') void ctx.resume().catch(() => undefined);
  const reader = res.body.getReader();
  let carry: Uint8Array | null = null;
  let when = ctx.currentTime + 0.05;
  let scheduled = 0;
  for (;;) {
    const { done, value } = await reader.read();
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
  return scheduled > 0;
}

export async function speakReply(text: string, lang: Lang): Promise<void> {
  if (!text.trim()) return;
  const key = keyOf(text, lang);
  const pending = prefetched.get(key);
  prefetched.delete(key);
  if (!pending && (await playStream(text, lang).catch(() => false))) { count('stream'); return; }
  const blob = await (pending ?? postSpeak(text, serverLang(lang)));
  if (!blob || typeof Audio === 'undefined' || typeof URL.createObjectURL !== 'function') { browserSpeak(text, lang); return; }
  current?.pause();
  const audio = new Audio(URL.createObjectURL(blob));
  current = audio;
  try { await audio.play(); count('wav'); } catch { browserSpeak(text, lang); }
}
