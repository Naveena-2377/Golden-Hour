// OWNER: M4. Loads the gap collection + worst stretches for the current filters; ignores stale responses.
import { useEffect, useState } from 'react';
import type { GapCollection, Stretch } from '../../../../../contracts/api.types';
import { getGaps, getStretches, type GapQuery } from '../../api/client';

export interface GapState { gaps: GapCollection | null; stretches: Stretch[]; source: 'api' | 'mock' | null; loading: boolean; error: string | null }

export function useGaps(q: GapQuery, minGap: number): GapState {
  const [s, setS] = useState<GapState>({ gaps: null, stretches: [], source: null, loading: true, error: null });
  useEffect(() => {
    let alive = true; setS((p) => ({ ...p, loading: true, error: null }));
    (async () => {
      try {
        const g = await getGaps(q);
        const st = await getStretches(q, minGap, g.data);
        if (alive) setS({ gaps: g.data, stretches: st.data, source: g.source, loading: false, error: null });
      } catch (e) { if (alive) setS((p) => ({ ...p, loading: false, error: String(e) })); }
    })();
    return () => { alive = false; };
  }, [q.category, q.period, q.dir, minGap]);   // eslint-disable-line react-hooks/exhaustive-deps
  return s;
}
