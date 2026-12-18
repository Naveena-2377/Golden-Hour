// OWNER: M4. Typed fetch wrapper. Types come from contracts/api.types.ts (wire names, snake_case). Falls back to ./mocks when no API is configured or reachable.
import type { Colour, Dir, GapCollection, Period, Stretch } from '../../../../contracts/api.types';

export const API_BASE: string = (import.meta as unknown as { env?: { VITE_API_BASE?: string } }).env?.VITE_API_BASE ?? '';
export const CORRIDOR_ID: string = (import.meta as unknown as { env?: { VITE_CORRIDOR_ID?: string } }).env?.VITE_CORRIDOR_ID ?? 'corridor-x';

export interface GapQuery { category: Colour; period: Period; dir: Dir | 'both' }
export interface Loaded<T> { data: T; source: 'api' | 'mock' }

async function getJson<T>(path: string, params: Record<string, string>): Promise<T> {
  const url = `${API_BASE}/v1${path}?${new URLSearchParams(params)}`;
  const ctl = new AbortController(); const id = setTimeout(() => ctl.abort(), 8000);
  try {
    const r = await fetch(url, { signal: ctl.signal });
    if (!r.ok) throw new Error(`${path} ${r.status}`);
    return (await r.json()) as T;
  } finally { clearTimeout(id); }
}
const base = (q: GapQuery) => ({ corridor: CORRIDOR_ID, category: q.category, period: q.period, ...(q.dir !== 'both' ? { dir: q.dir } : {}) });

export async function getGaps(q: GapQuery): Promise<Loaded<GapCollection>> {
  if (API_BASE) { try { return { data: await getJson<GapCollection>('/gaps', base(q)), source: 'api' }; } catch { /* API down: show clearly-labelled sample data */ } }
  const { mockGaps } = await import('./mocks');
  return { data: mockGaps(q), source: 'mock' };
}
export async function getStretches(q: GapQuery, minGap: number, current?: GapCollection): Promise<Loaded<Stretch[]>> {
  if (API_BASE) { try { const r = await getJson<{ stretches: Stretch[] }>('/gaps/stretches', { ...base(q), min_gap: String(minGap) }); return { data: r.stretches, source: 'api' }; } catch { /* fall through */ } }
  const { stretchesFrom } = await import('../features/gapmap/gapMath');
  return { data: stretchesFrom(current?.features ?? [], minGap), source: 'mock' };
}
