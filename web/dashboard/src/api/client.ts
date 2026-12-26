// OWNER: M4. Typed fetch wrapper. Types come from contracts/api.types.ts (wire names, snake_case).
// Data source is explicit: the live API when VITE_API_BASE is set, otherwise the pipeline output files in public/data/gaps/<corridor>/{category}_{period}.geojson.
// There is no silent fallback: a failed request is thrown to the UI, which shows an error with a retry button.
import type { Colour, Dir, GapCollection, Period, Stretch } from '../../../../contracts/api.types';
import { stretchesFrom, summarise } from '../features/gapmap/gapMath';

const env = (import.meta as unknown as { env?: Record<string, string | undefined> }).env ?? {};
export const API_BASE: string = env.VITE_API_BASE ?? '';
/** VITE_API_BASE defined (even empty = same origin via the dev proxy) selects the live API. Unset = pipeline output files. */
export const SERVER_MODE: boolean = env.VITE_API_BASE !== undefined;
export const CORRIDOR_ID: string = env.VITE_CORRIDOR_ID ?? 'corridor-x';
/** Folder holding one file per category and period: {category}_{period}.geojson. */
export const DATA_BASE: string = `${env.BASE_URL ?? '/'}data/gaps/${CORRIDOR_ID}`;

export const API_LABEL = 'Live API';
export type DataSource = 'api' | 'file';
/** Source label shown on the page. Pipeline output names the run it came from. */
export const sourceLabel = (src: DataSource, meta: GapCollection['meta'] | null): string =>
  src === 'api' ? API_LABEL : `Pipeline output (run ${meta?.run_id ?? 'unknown'})`;

export const gapFileUrl = (category: Colour, period: Period, base: string = DATA_BASE): string => `${base}/${category}_${period}.geojson`;

export interface GapQuery { category: Colour; period: Period; dir: Dir | 'both' }
/** summaryRecomputed is true when a direction filter changed the feature set and the summary was rebuilt from features. */
export interface Loaded<T> { data: T; source: DataSource; summaryRecomputed: boolean }

async function getJson<T>(path: string, params: Record<string, string>): Promise<T> {
  const url = `${API_BASE}/v1${path}?${new URLSearchParams(params)}`;
  const ctl = new AbortController(); const id = setTimeout(() => ctl.abort(), 8000);
  try {
    const r = await fetch(url, { signal: ctl.signal });
    if (!r.ok) throw new Error(`${path} returned HTTP ${r.status}`);
    return (await r.json()) as T;
  } finally { clearTimeout(id); }
}
const base = (q: GapQuery) => ({ corridor: CORRIDOR_ID, category: q.category, period: q.period, ...(q.dir !== 'both' ? { dir: q.dir } : {}) });

/** Loads one pipeline output file. Throws on HTTP failure or when the body is not a gap collection. */
export async function fetchGapFile(category: Colour, period: Period, fetchImpl: typeof fetch = fetch, base: string = DATA_BASE): Promise<GapCollection> {
  const url = gapFileUrl(category, period, base);
  const r = await fetchImpl(url);
  if (!r.ok) throw new Error(`${category}_${period}.geojson returned HTTP ${r.status}`);
  const body = (await r.json()) as GapCollection;
  if (body?.type !== 'FeatureCollection' || !Array.isArray(body.features) || !body.summary || !body.meta) throw new Error(`${category}_${period}.geojson is not a gap collection`);
  return body;
}

/** Applies the direction filter client-side. 'both' keeps the file's own summary; F/R recomputes it from the remaining features. */
export function filterDirection(f: GapCollection, dir: Dir | 'both'): Loaded<GapCollection> {
  if (dir === 'both') return { data: f, source: 'file', summaryRecomputed: false };
  const features = f.features.filter((x) => x.properties.dir === dir);
  const summary = summarise(features, { corridor: f.summary.corridor, category: f.summary.category, period: f.summary.period });
  return { data: { ...f, features, summary }, source: 'file', summaryRecomputed: true };
}

export async function getGaps(q: GapQuery, fetchImpl: typeof fetch = fetch): Promise<Loaded<GapCollection>> {
  if (SERVER_MODE) return { data: await getJson<GapCollection>('/gaps', base(q)), source: 'api', summaryRecomputed: false };
  return filterDirection(await fetchGapFile(q.category, q.period, fetchImpl), q.dir);
}

/** Worst stretches. With the API this is server-side; from files it is derived from the already-loaded features. */
export async function getStretches(q: GapQuery, minGap: number, current?: GapCollection): Promise<Stretch[]> {
  if (SERVER_MODE) return (await getJson<{ stretches: Stretch[] }>('/gaps/stretches', { ...base(q), min_gap: String(minGap) })).stretches;
  return stretchesFrom(current?.features ?? [], minGap);
}
