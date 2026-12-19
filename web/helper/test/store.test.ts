import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { refreshPack, loadStoredPack, loadExceptions, sha256Hex, type Source } from '../src/store/packStore';
import { hasForbiddenKey, toBatches, emit } from '../src/store/eventQueue';
import { evAll } from '../src/lib/idb';

const bytes = readFileSync(new URL('../public/packs/corridor-x.json', import.meta.url));
const good = JSON.parse(bytes.toString('utf8'));
const hex = createHash('sha256').update(bytes).digest('hex');
const manifest = (o = {}) => ({ pack_id: 'corridor-x', version: '2099.01.1', sha256: hex, size_bytes: bytes.length, built_at: '2026-12-16T09:00:00Z', demo: true, rules_version: '0.1-demo', pack_url: '/p', ...o });
const src: Source = { manifestUrl: 'http://x/m', packUrl: () => 'http://x/p', exceptionsUrl: 'http://x/e' };
const asPack = (v: string) => Buffer.from(JSON.stringify({ ...good, version: v }));

function mockFetch(routes: Record<string, () => Response | Promise<Response>>) {
  vi.stubGlobal('fetch', vi.fn(async (u: string) => { const f = routes[u]; if (!f) throw new Error('offline'); return f(); }));
}
const json = (o: unknown, ok = true) => new Response(JSON.stringify(o), { status: ok ? 200 : 500 });
beforeEach(() => vi.useRealTimers());
afterEach(() => vi.unstubAllGlobals());

describe('sha256Hex', () => { it('matches node crypto', async () => expect(await sha256Hex(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength))).toBe(hex)); });

describe('refreshPack', () => {
  it('installs a verified newer pack and stores it', async () => {
    const buf = asPack('2099.01.1'); const h = createHash('sha256').update(buf).digest('hex');
    mockFetch({ 'http://x/m': () => json(manifest({ sha256: h })), 'http://x/p': () => new Response(buf) });
    const p = await refreshPack('2026.12.1', [src]);
    expect(p?.version).toBe('2099.01.1');
    expect((await loadStoredPack())?.version).toBe('2099.01.1');
  });
  it('hash mismatch: keeps the previous good pack', async () => {
    const before = await loadStoredPack();
    mockFetch({ 'http://x/m': () => json(manifest({ version: '2099.02.1', sha256: 'deadbeef' })), 'http://x/p': () => new Response(asPack('2099.02.1')) });
    expect(await refreshPack('2099.01.1', [src])).toBeNull();
    expect((await loadStoredPack())?.version).toBe(before?.version);
  });
  it('same version: nothing to do', async () => {
    mockFetch({ 'http://x/m': () => json(manifest({ version: '2026.12.1' })) });
    expect(await refreshPack('2026.12.1', [src])).toBeNull();
  });
  it('offline or server error: returns null, never throws', async () => {
    mockFetch({}); expect(await refreshPack('1', [src])).toBeNull();
    mockFetch({ 'http://x/m': () => json({}, false) }); expect(await refreshPack('1', [src])).toBeNull();
  });
  it('pack whose version differs from its manifest is rejected', async () => {
    const buf = asPack('9.9.9'); const h = createHash('sha256').update(buf).digest('hex');
    mockFetch({ 'http://x/m': () => json(manifest({ version: '2099.03.1', sha256: h })), 'http://x/p': () => new Response(buf) });
    expect(await refreshPack('1', [src])).toBeNull();
  });
  it('falls through to the next source when the first is down', async () => {
    const buf = asPack('2099.04.1'); const h = createHash('sha256').update(buf).digest('hex');
    const b: Source = { manifestUrl: 'http://b/m', packUrl: () => 'http://b/p', exceptionsUrl: 'http://b/e' };
    mockFetch({ 'http://b/m': () => json(manifest({ version: '2099.04.1', sha256: h })), 'http://b/p': () => new Response(buf) });
    expect((await refreshPack('1', [src, b]))?.version).toBe('2099.04.1');
  });
});

describe('exceptions', () => {
  it('fresh when reachable; cached copy when offline; empty when neither', async () => {
    const f = { corridor: 'c', generated_at: 'x', exceptions: [{ id: 1, hospital_id: 'H002', capability: 'ct', from_ts: 'a', until_ts: 'b' }] };
    mockFetch({ 'http://x/e': () => json(f) });
    expect((await loadExceptions([src])).fresh).toBe(true);
    mockFetch({});
    const off = await loadExceptions([src]); expect(off.fresh).toBe(false); expect(off.exceptions).toHaveLength(1);
  });
});

describe('event queue privacy and batching', () => {
  it('detects forbidden keys at any depth', () => {
    expect(hasForbiddenKey({ lat: 1 })).toBe(true); expect(hasForbiddenKey({ a: { Longitude: 1 } })).toBe(true); expect(hasForbiddenKey({ a: [{ phone: 'x' }] })).toBe(true);
    expect(hasForbiddenKey({ point_id: 'P0420F', accuracy_bucket: 'lt50', lang: 'ta' })).toBe(false);
  });
  it('emit() drops a payload carrying coordinates; stores a clean one', async () => {
    const ctx = { caseId: 'case-priv', packVersion: '1', rulesVersion: '0.1-demo' };
    expect(await emit(ctx, 'location_fixed', { lat: 12.9, lon: 80.1 })).toBe(false);
    expect(await emit(ctx, 'location_fixed', { point_id: 'P0420F', accuracy_bucket: 'lt50' })).toBe(true);
    const mine = (await evAll<{ case_id: string; seq: number; payload: object }>()).filter((e) => e.value.case_id === 'case-priv');
    expect(mine).toHaveLength(1); expect(mine[0].value.seq).toBe(1);
    expect(JSON.stringify(mine)).not.toMatch(/"lat"|"lon"/);
  });
  it('batches are <= 100 events, grouped per case, ordered by seq', () => {
    const ev = Array.from({ length: 250 }, (_, i) => ({ case_id: 'a', seq: 250 - i, ts: 't', type: 'answer', payload: {}, pack_version: '1', rules_version: 'r' }));
    const b = toBatches(ev);
    expect(b.map((x) => x.events.length)).toEqual([100, 100, 50]); expect(b[0].events[0].seq).toBe(1);
  });
});
