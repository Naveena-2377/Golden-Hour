// OWNER: M4. Tiny IndexedDB wrapper (no library: size budget). Falls back to memory where IndexedDB does not exist (tests, private mode).
const DB = 'golden-hour', VERSION = 1;
const mem = { kv: new Map<string, unknown>(), ev: [] as { key: number; value: unknown }[], seq: 0 };
const hasIdb = () => typeof indexedDB !== 'undefined';

function open(): Promise<IDBDatabase> {
  return new Promise((res, rej) => {
    const r = indexedDB.open(DB, VERSION);
    r.onupgradeneeded = () => { r.result.createObjectStore('kv'); r.result.createObjectStore('events', { autoIncrement: true }); };
    r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error);
  });
}
function tx<T>(store: 'kv' | 'events', mode: IDBTransactionMode, f: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  return open().then((db) => new Promise<T>((res, rej) => {
    const r = f(db.transaction(store, mode).objectStore(store));
    r.onsuccess = () => { res(r.result); db.close(); }; r.onerror = () => { rej(r.error); db.close(); };
  }));
}
export async function kvGet<T>(key: string): Promise<T | undefined> {
  if (!hasIdb()) return mem.kv.get(key) as T | undefined;
  try { return (await tx<T>('kv', 'readonly', (s) => s.get(key))) ?? undefined; } catch { return undefined; }
}
/** One put = one atomic transaction: a half-written pack can never be read back. */
export async function kvSet(key: string, value: unknown): Promise<boolean> {
  if (!hasIdb()) { mem.kv.set(key, value); return true; }
  try { await tx('kv', 'readwrite', (s) => s.put(value, key)); return true; } catch { return false; }
}
export async function evAdd(value: unknown): Promise<void> {
  if (!hasIdb()) { mem.ev.push({ key: ++mem.seq, value }); return; }
  try { await tx('events', 'readwrite', (s) => s.add(value)); } catch { /* queue is best-effort */ }
}
export async function evAll<T>(): Promise<{ key: number; value: T }[]> {
  if (!hasIdb()) return mem.ev.map((e) => ({ key: e.key, value: e.value as T }));
  try {
    const db = await open();
    return await new Promise((res, rej) => {
      const out: { key: number; value: T }[] = []; const r = db.transaction('events', 'readonly').objectStore('events').openCursor();
      r.onsuccess = () => { const c = r.result; if (c) { out.push({ key: c.key as number, value: c.value as T }); c.continue(); } else { db.close(); res(out); } };
      r.onerror = () => { db.close(); rej(r.error); };
    });
  } catch { return []; }
}
export async function evDelete(keys: number[]): Promise<void> {
  if (!keys.length) return;
  if (!hasIdb()) { mem.ev = mem.ev.filter((e) => !keys.includes(e.key)); return; }
  try {
    const db = await open(); const t = db.transaction('events', 'readwrite'); const s = t.objectStore('events');
    keys.forEach((k) => s.delete(k));
    await new Promise<void>((res) => { t.oncomplete = () => { db.close(); res(); }; t.onerror = () => { db.close(); res(); }; });
  } catch { /* ignore */ }
}
