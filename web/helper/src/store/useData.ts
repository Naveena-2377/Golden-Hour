// OWNER: M4. Loads pack + exceptions: cached first (instant, works offline), then refreshes in the background.
// A newer pack/exception list is held back until the person is on HOME so a result never changes under their eyes.
import { useCallback, useEffect, useRef, useState } from 'react';
import type { ApiException, Pack } from 'engine';
import { loadExceptions, loadStoredPack, refreshPack } from './packStore';

export interface Data { pack: Pack; exceptions: ApiException[] }
export interface DataState { data: Data | null; failed: boolean; hasPending: boolean; applyPending: () => void }

export function useData(): DataState {
  const [data, setData] = useState<Data | null>(null);
  const [failed, setFailed] = useState(false);
  const [hasPending, setHasPending] = useState(false);
  const pending = useRef<Partial<Data>>({});
  const current = useRef<Data | null>(null); current.current = data;

  useEffect(() => {
    let alive = true;
    (async () => {
      const [stored, ex] = await Promise.all([loadStoredPack(), loadExceptions()]);
      let pack = stored;
      if (!pack) pack = await refreshPack(undefined);                      // first ever load: network / bundled files
      if (!alive) return;
      if (!pack) { setFailed(true); return; }
      setData({ pack, exceptions: ex.exceptions });
      if (stored) {                                                         // had a cached pack: look for a newer one quietly
        const fresh = await refreshPack(stored.version);
        if (alive && fresh) { pending.current.pack = fresh; setHasPending(true); }
      }
    })();
    const onOnline = async () => {
      const cur = current.current; if (!cur) return;
      const [fresh, ex] = await Promise.all([refreshPack(cur.pack.version), loadExceptions()]);
      if (fresh) pending.current.pack = fresh;
      pending.current.exceptions = ex.exceptions; setHasPending(true);
    };
    window.addEventListener('online', onOnline);
    return () => { alive = false; window.removeEventListener('online', onOnline); };
  }, []);

  const applyPending = useCallback(() => {
    const p = pending.current; pending.current = {}; setHasPending(false);
    setData((d) => (d ? { pack: p.pack ?? d.pack, exceptions: p.exceptions ?? d.exceptions } : d));
  }, []);
  return { data, failed, hasPending, applyPending };
}
