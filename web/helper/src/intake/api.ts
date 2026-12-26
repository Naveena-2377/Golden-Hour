// Calls to the Golden Hour server's intake routes. Each returns null on any failure: the screen then keeps working
// with the tap buttons. Timeouts keep a slow network from blocking an emergency.
import { API_BASE, SERVER_MODE } from '../lib/api';
import type { Extracted } from './mapping';

export interface TurnResult {
  understood: string; reply: string; extracted: Extracted[]; signs: string[]; next_question: string | null; options: string[];
  urgent_108: boolean; ready_for_hospitals: boolean; dropped: number;
  /** The reply in Tamil script, spoken for Tanglish turns (shown text stays as written). */
  spoken_ta: string | null;
}

async function call(path: string, init: RequestInit, timeoutMs: number, signal?: AbortSignal): Promise<Response | null> {
  if (!SERVER_MODE || (typeof navigator !== 'undefined' && navigator.onLine === false)) return null;
  const ctl = new AbortController(); const id = setTimeout(() => ctl.abort(), timeoutMs);
  let fetchSignal: AbortSignal = ctl.signal;
  if (signal) {
    if (typeof AbortSignal.any === 'function') {
      fetchSignal = AbortSignal.any([ctl.signal, signal]);
    } else if (signal.aborted) {
      ctl.abort();
    } else {
      // Keep the listener: the caller may abort while the response body is still being read.
      signal.addEventListener('abort', () => ctl.abort(), { once: true });
    }
  }
  try {
    const r = await fetch(`${API_BASE}${path}`, { ...init, signal: fetchSignal });
    return r.ok ? r : null;
  } catch { return null; } finally { clearTimeout(id); }
}

/** Rejects when the timer ends or the caller aborts, so a body read cannot hang. */
function withTimeout<T>(p: Promise<T>, ms: number, signal?: AbortSignal): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('timeout')), ms);
    const fail = () => { clearTimeout(timer); reject(new Error('aborted')); };
    if (signal) {
      if (signal.aborted) { fail(); return; }
      signal.addEventListener('abort', fail, { once: true });
    }
    p.then(
      (value) => { clearTimeout(timer); signal?.removeEventListener('abort', fail); resolve(value); },
      (error) => { clearTimeout(timer); signal?.removeEventListener('abort', fail); reject(error); },
    );
  });
}

export async function postTurn(body: { transcript: string; language: 'en' | 'ta' | 'tanglish'; known: Record<string, unknown>; history: { role: string; text: string }[] }): Promise<TurnResult | null> {
  const r = await call('/v2/intake/turn', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) }, 20000);
  if (!r) return null;
  try { return (await r.json()) as TurnResult; } catch { return null; }
}

export async function postTranscribe(pcm: Uint8Array, language?: 'en' | 'ta' | 'tanglish'): Promise<string | null> {
  const q = language ? `?language=${language}` : '';
  const r = await call(`/v2/intake/transcribe${q}`, { method: 'POST', headers: { 'content-type': 'application/octet-stream' }, body: new Blob([pcm as BlobPart], { type: 'application/octet-stream' }) }, 20000);
  if (!r) return null;
  try { const j = (await r.json()) as { transcript?: string }; return j.transcript ?? null; } catch { return null; }
}

export async function postSpeak(text: string, language: 'en' | 'ta' | 'tanglish', signal?: AbortSignal): Promise<Blob | null> {
  const r = await call('/v2/intake/speak', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ text, language }) }, 12000, signal);
  if (!r) return null;
  try { return await withTimeout(r.blob(), 12000, signal); } catch { return null; }
}

/** Streamed speech: raw 16-bit mono PCM at 24 kHz as it is produced. Null when the server cannot stream. */
export async function postSpeakStream(text: string, language: 'en' | 'ta' | 'tanglish', signal?: AbortSignal): Promise<Response | null> {
  const r = await call('/v2/intake/speak-stream', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ text, language }) }, 12000, signal);
  return r && r.body ? r : null;
}
