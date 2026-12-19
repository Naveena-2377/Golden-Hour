// OWNER: M4. Gap Map page: the map is the hero, compact filter bar above, numbers beside it (PRD 15).
import { useState } from 'react';
import type { Colour, Dir, Period, Stretch } from '../../../../contracts/api.types';
import { GapMap } from '../features/gapmap/GapMap';
import { FilterBar, Legend, Stretches, Summary } from '../features/gapmap/Panels';
import { useGaps } from '../features/gapmap/useGaps';

export function GapMapPage() {
  const [category, setCategory] = useState<Colour>('red');
  const [period, setPeriod] = useState<Period>('day');
  const [dir, setDir] = useState<Dir | 'both'>('both');
  const [minGap, setMinGap] = useState(10);
  const [focus, setFocus] = useState<Stretch | null>(null);
  const s = useGaps({ category, period, dir }, minGap);
  const g = s.gaps;
  return (
    <>
      {g?.meta.synthetic && <div className="banner banner--synthetic" role="note" data-testid="synthetic-banner">SYNTHETIC DATA: sample values for development, not real road or hospital data.</div>}
      {s.source === 'mock' && <div className="banner" role="status" data-testid="mock-banner">Showing bundled sample data (API not configured or unreachable).</div>}
      <FilterBar category={category} period={period} dir={dir} minGap={minGap} set={{ category: (v) => { setCategory(v); setFocus(null); }, period: (v) => { setPeriod(v); setFocus(null); }, dir: (v) => { setDir(v); setFocus(null); }, minGap: (v) => { setMinGap(v); setFocus(null); } }} />
      <div className="layout">
        <div className="mapwrap">
          {s.loading && <div className="overlay" role="status">Loading…</div>}
          {s.error && <div className="overlay overlay--err" role="alert">Could not load gap data: {s.error}</div>}
          {g && <GapMap features={g.features} focus={focus} />}
        </div>
        <aside className="side">
          {g && <Summary s={g.summary} />}
          <Stretches items={s.stretches} focus={focus} onFocus={setFocus} minGap={minGap} />
          <Legend />
          {g && (
            <section className="panel small" aria-label="Assumptions">
              <h2>Assumptions</h2>
              <p>Day ×{g.meta.assumptions.speed_day}, night ×{g.meta.assumptions.speed_night} (assumed multipliers, not observed times). Stabilise scenarios: {g.meta.assumptions.stabilise_min.join(' and ')} min.</p>
              <p>Pack {g.meta.pack_version} · rules {g.meta.rules_version} · OSM {g.meta.osm_date}. Designated does not mean available right now.</p>
            </section>
          )}
        </aside>
      </div>
    </>
  );
}
