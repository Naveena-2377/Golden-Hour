// OWNER: M4. Gap Map page: the map is the hero, compact filter bar above, numbers beside it (PRD 15).
import { useState } from 'react';
import type { Colour, Dir, GapFeature, Period } from '../../../../contracts/api.types';
import { API_BASE, SERVER_MODE, sourceLabel } from '../api/client';
import { Caveats, FilterBar, Legend, Stretches, Summary } from '../features/gapmap/Panels';
import { GapMap, inRange, type FocusRange } from '../features/gapmap/GapMap';
import { useGaps } from '../features/gapmap/useGaps';

export function GapMapPage() {
  const [category, setCategory] = useState<Colour>('red');
  const [period, setPeriod] = useState<Period>('day');
  const [dir, setDir] = useState<Dir | 'both'>('both');
  const [minGap, setMinGap] = useState(10);
  const [focus, setFocus] = useState<FocusRange | null>(null);
  const s = useGaps({ category, period, dir }, minGap);
  const g = s.gaps;
  const empty = g !== null && g.features.length === 0;
  const clearFocus = () => setFocus(null);

  // Clicking a km segment focuses the worst-stretch range containing it, or just that km if it is below the threshold.
  const onSegmentClick = (f: GapFeature) => {
    const containing = s.stretches.find((st) => inRange(f, { dir: st.dir, km_from: st.km_from, km_to: st.km_to }));
    const r: FocusRange = containing ? { dir: containing.dir, km_from: containing.km_from, km_to: containing.km_to } : { dir: f.properties.dir, km_from: f.properties.km, km_to: f.properties.km + 1 };
    setFocus((p) => (p && p.dir === r.dir && p.km_from === r.km_from && p.km_to === r.km_to ? null : r));
  };

  const banner = s.source ? sourceLabel(s.source, g?.meta ?? null) : s.error ? 'unavailable' : 'loading…';
  return (
    <>
      <div className="banner" role="status" data-testid="source-banner">Data source: {banner}{s.error && !s.loading ? ` (${SERVER_MODE ? 'live API request failed' : 'pipeline output file could not be loaded'})` : ''}</div>
      {g?.meta.synthetic && <div className="banner banner--synthetic" role="note" data-testid="synthetic-banner">SYNTHETIC DATA: generated values, not real road or hospital data.</div>}
      <FilterBar category={category} period={period} dir={dir} minGap={minGap} set={{ category: (v) => { setCategory(v); clearFocus(); }, period: (v) => { setPeriod(v); clearFocus(); }, dir: (v) => { setDir(v); clearFocus(); }, minGap: (v) => { setMinGap(v); clearFocus(); } }} />
      <div className="layout">
        <div className="mapwrap">
          {s.loading && <div className="overlay" role="status">Loading…</div>}
          {s.error && !s.loading && (
            <div className="overlay overlay--err" role="alert" data-testid="load-error">
              <div>Could not load gap data: {s.error}</div>
              <button type="button" onClick={s.retry} className="retry">Retry</button>
            </div>
          )}
          {empty && !s.loading && <div className="empty" role="status" data-testid="empty-state">No gap data for this selection</div>}
          {g && !empty && <GapMap features={g.features} focus={focus} onSegmentClick={onSegmentClick} />}
        </div>
        <aside className="side">
          {empty && <section className="panel" aria-label="Summary"><p>No gap data for this selection.</p></section>}
          {g && !empty && <Summary s={g.summary} recomputed={s.summaryRecomputed} />}
          {!empty && <Stretches items={s.stretches} focus={focus} onFocus={setFocus} minGap={minGap} />}
          {g && <Caveats meta={g.meta} />}
          <Legend />
          {g && (
            <section className="panel small" aria-label="Assumptions">
              <h2>Assumptions</h2>
              <p>Day ×{g.meta.assumptions.speed_day}, night ×{g.meta.assumptions.speed_night} (assumed multipliers, not observed times). Stabilise scenarios: {g.meta.assumptions.stabilise_min.join(' and ')} min.</p>
              <p>Pack {g.meta.pack_version} · rules {g.meta.rules_version} · OSM {g.meta.osm_date}. Designated does not mean available right now.</p>
            </section>
          )}
          <p className="small attribution" data-testid="attribution">Map data &copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> contributors</p>
        </aside>
      </div>
    </>
  );
}
