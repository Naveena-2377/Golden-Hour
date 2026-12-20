// OWNER: M4. Loads the gap collection + worst stretches for the current filters; ignores stale responses.
// Errors are surfaced (no silent fallback). retry() re-runs the same request.
import { useCallback, useEffect, useState } from 'react';
import type { GapCollection, Stretch } from '../../../../../contracts/api.types';
import { getGaps, getStretches, type DataSource, type GapQuery } from '../../api/client';

export interface GapState {
  gaps: GapCollection | null;
  stretches: Stretch[];
  source: DataSource | null;
  summaryRecomputed: boolean;
  loading: boolean;
  error: string | null;
  retry: () => void;
}

export function useGaps(q: GapQuery, minGap: number): GapState {
  const [attempt, setAttempt] = useState(0);
  const [s, setS] = useState<Omit<GapState, 'retry'>>({ gaps: null, stretches: [], source: null, summaryRecomputed: false, loading: true, error: null });
  useEffect(() => {
    let alive = true;
    setS((p) => ({ ...p, loading: true, error: null }));
    (async () => {
      try {
        const g = await getGaps(q);
        const stretches = await getStretches(q, minGap, g.data);
        if (alive) setS({ gaps: g.data, stretches, source: g.source, summaryRecomputed: g.summaryRecomputed, loading: false, error: null });
      } catch (e) {
        if (alive) setS({ gaps: null, stretches: [], source: null, summaryRecomputed: false, loading: false, error: e instanceof Error ? e.message : String(e) });
      }
    })();
    return () => { alive = false; };
  }, [q.category, q.period, q.dir, minGap, attempt]);   // eslint-disable-line react-hooks/exhaustive-deps
  const retry = useCallback(() => setAttempt((a) => a + 1), []);
  return { ...s, retry };
}
