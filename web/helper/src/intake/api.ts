// Calls to the Golden Hour server's intake routes. Each returns null on any failure: the screen then keeps working
// with the tap buttons. Timeouts keep a slow network from blocking an emergency.
import { API_BASE } from '../lib/api';
import type { Extracted } from './mapping';

export interface TurnResult {
  understood: string; reply: string; extracted: Extracted[]; signs: string[]; next_question: string | null; options: string[];
  urgent_108: boolean; ready_for_hospitals: boolean; dropped: number;
  /** The reply in Tamil script, spoken for Tanglish turns (shown text stays as written). */
  spoken_ta: string | null;
}

async function call(path: string, init: RequestInit, timeoutMs: number): Promise<Response | null> {
  if (!API_BASE || (typeof navigator !== 'undefined' && navigator.onLine === false)) return null;
  const ctl = new AbortController(); const id = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    const r = await fetch(`${API_BASE}${path}`, { ...init, signal: ctl.signal });
    return r.ok ? r : null;
  } catch { return null; } finally { clearTimeout(id); }
}

export async function postTurn(body: { transcript: string; language: 'en' | 'ta' | 'tanglish'; known: Record<string, unknown>; history: { role: string; text: string }[] }): Promise<TurnResult | null> {
  const r = await call('/v2/intake/turn', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) }, 20000);
  if (!r) return null;
  try { return (await r.json()) as TurnResult; } catch { return null; }
}

export async function postTranscribe(pcm: Uint8Array): Promise<string | null> {
  const r = await call('/v2/intake/transcribe', { method: 'POST', headers: { 'content-type': 'application/octet-stream' }, body: new Blob([pcm as BlobPart], { type: 'application/octet-stream' }) }, 20000);
  if (!r) return null;
  try { const j = (await r.json()) as { transcript?: string }; return j.transcript ?? null; } catch { return null; }
}

export async function postSpeak(text: string, language: 'en' | 'ta' | 'tanglish'): Promise<Blob | null> {
  const r = await call('/v2/intake/speak', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ text, language }) }, 12000);
  return r ? r.blob() : null;
}

/** Streamed speech: raw 16-bit mono PCM at 24 kHz as it is produced. Null when the server cannot stream. */
export async function postSpeakStream(text: string, language: 'en' | 'ta' | 'tanglish'): Promise<Response | null> {
  const r = await call('/v2/intake/speak-stream', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ text, language }) }, 12000);
  return r && r.body ? r : null;
}
