// OWNER: M4. M4-07: fetch manifest (3 s timeout), fetch pack, verify SHA-256, atomic swap, keep previous good pack on ANY failure.
import type { ApiException, ExceptionsFile, Manifest, Pack } from 'engine';
import { API_BASE, CORRIDOR_ID, SERVER_MODE } from '../lib/api';
import { kvGet, kvSet } from '../lib/idb';

export const MANIFEST_TIMEOUT_MS = 3000;
export const PACK_TIMEOUT_MS = 15000;

export interface Source { manifestUrl: string; packUrl: (m: Manifest) => string; exceptionsUrl: string }
/** API first (when configured), then the files bundled with the app so a serverless deployment still works. */
export function defaultSources(): Source[] {
  const bundled: Source = { manifestUrl: '/packs/manifest.json', packUrl: (m) => `/packs/${m.pack_id}.json`, exceptionsUrl: '/exceptions.json' };
  if (!SERVER_MODE) return [bundled];
  return [{ manifestUrl: `${API_BASE}/v1/packs/${CORRIDOR_ID}/manifest`, packUrl: (m) => `${API_BASE}${m.pack_url}`, exceptionsUrl: `${API_BASE}/v1/exceptions/${CORRIDOR_ID}` }, bundled];
}

export async function fetchTimeout(url: string, ms: number): Promise<Response> {
  const ctl = new AbortController(); const id = setTimeout(() => ctl.abort(), ms);
  try { return await fetch(url, { signal: ctl.signal, cache: 'no-cache' }); } finally { clearTimeout(id); }
}
export async function sha256Hex(buf: ArrayBuffer): Promise<string | null> {
  if (typeof crypto === 'undefined' || !crypto.subtle) return null;       // insecure context: cannot verify, so we must not install
  const d = new Uint8Array(await crypto.subtle.digest('SHA-256', buf));
  return Array.from(d, (b) => b.toString(16).padStart(2, '0')).join('');
}

interface StoredPack { version: string; sha256: string; pack: Pack; savedAt: string }
export async function loadStoredPack(): Promise<Pack | null> {
  const s = await kvGet<StoredPack>('pack');
  return s?.pack?.points?.length ? s.pack : null;
}

/** Returns a VERIFIED, newly stored pack, or null (same version, offline, bad hash, bad shape...). The previous pack is never touched on failure. */
export async function refreshPack(currentVersion: string | undefined, sources: Source[] = defaultSources()): Promise<Pack | null> {
  for (const src of sources) {
    try {
      const mr = await fetchTimeout(src.manifestUrl, MANIFEST_TIMEOUT_MS);
      if (!mr.ok) continue;
      const man = (await mr.json()) as Manifest;
      if (currentVersion && man.version === currentVersion) return null;    // already current
      const pr = await fetchTimeout(src.packUrl(man), PACK_TIMEOUT_MS);
      if (!pr.ok) continue;
      const buf = await pr.arrayBuffer();
      const hex = await sha256Hex(buf);
      if (!hex || hex !== man.sha256) continue;                              // corrupt or unverifiable: keep what we have
      const pack = JSON.parse(new TextDecoder().decode(buf)) as Pack;
      if (pack.version !== man.version || !Array.isArray(pack.points) || !pack.points.length || !pack.hospitals || !pack.rules) continue;
      if (!(await kvSet('pack', { version: pack.version, sha256: hex, pack, savedAt: new Date().toISOString() } satisfies StoredPack))) return null;
      return pack;
    } catch { /* timeout / offline / bad JSON: try the next source */ }
  }
  return null;
}

/** Network-first with a 3 s timeout, then the cached copy, else none (= every hospital stays "designated, not currently verified"). */
export async function loadExceptions(sources: Source[] = defaultSources()): Promise<{ exceptions: ApiException[]; fresh: boolean }> {
  for (const src of sources) {
    try {
      const r = await fetchTimeout(src.exceptionsUrl, MANIFEST_TIMEOUT_MS);
      if (!r.ok) continue;
      const f = (await r.json()) as ExceptionsFile;
      if (!Array.isArray(f.exceptions)) continue;
      await kvSet('exceptions', f);
      return { exceptions: f.exceptions, fresh: true };
    } catch { /* next */ }
  }
  const cached = await kvGet<ExceptionsFile>('exceptions');
  return { exceptions: cached?.exceptions ?? [], fresh: false };
}
