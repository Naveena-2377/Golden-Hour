// OWNER: M4. FR-25: anonymous case log. IndexedDB queue, batches of <= 100, idempotent on (case_id, seq), retry with backoff.
// PRIVACY (NFR-08): payloads containing lat/lon/name/phone/email/photo are DROPPED here, before anything is stored.
import { SERVER_MODE, apiUrl } from '../lib/api';
import { evAdd, evAll, evDelete } from '../lib/idb';

export const FORBIDDEN_KEYS = new Set(['lat', 'lon', 'latitude', 'longitude', 'name', 'phone', 'email', 'photo']);
export const MAX_BATCH = 100;
export const MAX_QUEUE = 2000;

export function hasForbiddenKey(v: unknown): boolean {
  if (Array.isArray(v)) return v.some(hasForbiddenKey);
  if (v && typeof v === 'object') return Object.entries(v as object).some(([k, x]) => FORBIDDEN_KEYS.has(k.toLowerCase()) || hasForbiddenKey(x));
  return false;
}
export interface QueuedEvent { case_id: string; seq: number; ts: string; type: string; payload: Record<string, unknown>; pack_version: string; rules_version: string }
export function toBatches(events: QueuedEvent[], max = MAX_BATCH): { case_id: string; pack_version: string; rules_version: string; events: Omit<QueuedEvent, 'case_id' | 'pack_version' | 'rules_version'>[] }[] {
  const by = new Map<string, QueuedEvent[]>();
  for (const e of events) { const k = `${e.case_id}|${e.pack_version}|${e.rules_version}`; (by.get(k) ?? by.set(k, []).get(k)!).push(e); }
  const out = [];
  for (const list of by.values()) {
    list.sort((a, b) => a.seq - b.seq);
    for (let i = 0; i < list.length; i += max)
      out.push({ case_id: list[0].case_id, pack_version: list[0].pack_version, rules_version: list[0].rules_version, events: list.slice(i, i + max).map(({ seq, ts, type, payload }) => ({ seq, ts, type, payload })) });
  }
  return out;
}

const seqs = new Map<string, number>();
let timer: ReturnType<typeof setTimeout> | null = null; let failures = 0; let flushing = false;

export async function emit(ctx: { caseId: string; packVersion: string; rulesVersion: string }, type: string, payload: Record<string, unknown>): Promise<boolean> {
  if (hasForbiddenKey(payload)) { if (import.meta.env?.DEV) console.warn('[eventQueue] dropped event with forbidden key', type); return false; }
  const seq = (seqs.get(ctx.caseId) ?? 0) + 1; seqs.set(ctx.caseId, seq);
  const all = await evAll<QueuedEvent>();
  if (all.length >= MAX_QUEUE) await evDelete(all.slice(0, all.length - MAX_QUEUE + 1).map((e) => e.key));   // bounded: oldest go first
  await evAdd({ case_id: ctx.caseId, seq, ts: new Date().toISOString(), type, payload, pack_version: ctx.packVersion, rules_version: ctx.rulesVersion } satisfies QueuedEvent);
  schedule(2000);
  return true;
}
function schedule(ms: number) { if (!SERVER_MODE || timer) return; timer = setTimeout(() => { timer = null; void flush(); }, ms); }

/** Sends queued batches. Deletes only what the server accepted (202). Failure keeps everything and backs off 5s, 15s, 45s ... max 5 min. */
export async function flush(): Promise<void> {
  if (!SERVER_MODE || flushing || !navigator.onLine) return;
  flushing = true;
  try {
    const all = await evAll<QueuedEvent>(); if (!all.length) { failures = 0; return; }
    const keyOf = new Map(all.map((e) => [`${e.value.case_id}|${e.value.seq}`, e.key]));
    for (const b of toBatches(all.map((e) => e.value))) {
      const r = await fetch(apiUrl('/events'), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) });
      if (r.status === 202 || r.status === 400) await evDelete(b.events.map((e) => keyOf.get(`${b.case_id}|${e.seq}`)!).filter((k) => k !== undefined));   // 400 = permanently invalid: do not retry forever
      else throw new Error(`events ${r.status}`);
    }
    failures = 0;
  } catch { failures++; schedule(Math.min(300_000, 5000 * 3 ** (failures - 1))); }
  finally { flushing = false; }
}
export function startAutoFlush() { window.addEventListener('online', () => void flush()); void flush(); }
