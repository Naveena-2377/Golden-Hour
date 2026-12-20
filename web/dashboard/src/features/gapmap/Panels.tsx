// OWNER: M4. Filter bar, legend, summary panel, worst stretches list. Numbers use tabular figures.
import type { Colour, Dir, GapCollection, GapSummary, Period, Stretch } from '../../../../../contracts/api.types';
import { BINS, NO_HOSPITAL } from './gapMath';
import { sameRange, type FocusRange } from './GapMap';

function Seg<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: { v: T; t: string }[]; onChange: (v: T) => void }) {
  return (
    <div className="seg" role="group" aria-label={label}>
      <span className="seg__label">{label}</span>
      {options.map((o) => <button key={o.v} type="button" aria-pressed={value === o.v} onClick={() => onChange(o.v)} data-testid={`${label}-${o.v}`}>{o.t}</button>)}
    </div>
  );
}
export function FilterBar(p: { category: Colour; period: Period; dir: Dir | 'both'; minGap: number; set: { category: (v: Colour) => void; period: (v: Period) => void; dir: (v: Dir | 'both') => void; minGap: (v: number) => void } }) {
  return (
    <div className="filters">
      <Seg label="Category" value={p.category} onChange={p.set.category} options={[{ v: 'red', t: 'Red' }, { v: 'yellow', t: 'Yellow' }, { v: 'green', t: 'Green' }]} />
      <Seg label="Time" value={p.period} onChange={p.set.period} options={[{ v: 'day', t: 'Day' }, { v: 'night', t: 'Night' }]} />
      <Seg label="Direction" value={p.dir} onChange={p.set.dir} options={[{ v: 'both', t: 'Both' }, { v: 'F', t: 'Forward' }, { v: 'R', t: 'Reverse' }]} />
      <Seg label="Worst stretches from" value={String(p.minGap)} onChange={(v) => p.set.minGap(Number(v))} options={[{ v: '10', t: '10 min' }, { v: '20', t: '20 min' }, { v: '30', t: '30 min' }]} />
    </div>
  );
}
/** Caveats from the run metadata. Shown on the page at all times the data is shown. */
export function Caveats({ meta }: { meta: GapCollection['meta'] }) {
  const mult = meta.assumptions.speed_day === meta.assumptions.speed_night ? `${meta.assumptions.speed_day}` : `${meta.assumptions.speed_day} day / ${meta.assumptions.speed_night} night`;
  const items = [
    'Coordinates are OSM candidates, not verified.',
    'Designations from curated draft data.',
    `Rules are draft (${meta.rules_version}).`,
    `Travel times are road-network estimates at ${mult} speed multiplier, not measured.`,
  ];
  return (
    <section className="panel caveats" aria-label="Caveats" data-testid="caveats">
      <h2>Read before using these numbers</h2>
      <ul>{items.map((t) => <li key={t}>{t}</li>)}</ul>
    </section>
  );
}

export function Legend() {
  return (
    <section className="panel" aria-label="Legend">
      <h2>Extra time to a suitable hospital (min)</h2>
      <ul className="legend">
        {BINS.map((b) => <li key={b.id}><i style={{ background: b.color }} aria-hidden="true" /><span className="num">{b.label} min</span></li>)}
        <li><i className="dashed" style={{ borderTopColor: NO_HOSPITAL.color }} aria-hidden="true" /><span>{NO_HOSPITAL.label}</span></li>
      </ul>
      <p className="small legend__note">Grey dotted line on the map = no suitable hospital found for that kilometre. It has no extra-time value and is left out of the median and worst gap.</p>
    </section>
  );
}
/** One decimal for display; the underlying values are not rounded. */
const fmt = (v: string | number): string | number => (typeof v === 'number' && !Number.isInteger(v) ? Math.round(v * 10) / 10 : v);

export function Summary({ s, recomputed }: { s: GapSummary; recomputed?: boolean }) {
  const Stat = ({ k, v, unit }: { k: string; v: string | number; unit?: string }) => <div className="stat"><dt>{k}</dt><dd className="num">{fmt(v)}{unit && <small> {unit}</small>}</dd></div>;
  return (
    <section className="panel" aria-label="Summary" data-testid="summary">
      <h2>Summary · {s.category} · {s.period}</h2>
      <dl className="stats">
        <Stat k="Affected km" v={s.km_with_gap} unit={`of ${s.total_km}`} />
        <Stat k="Median gap" v={s.median_gap_min} unit="min" />
        <Stat k="Worst gap" v={s.worst_gap_min} unit="min" />
        <Stat k="Km over 10 min" v={s.km_over_10} />
        <Stat k="Km over 20 min" v={s.km_over_20} />
        <Stat k="Km over 30 min" v={s.km_over_30} />
      </dl>
      {recomputed && <p className="small" data-testid="summary-recomputed">Direction filter applied: this summary was recomputed from the features shown (same definitions as the pipeline, may differ from the file total by about 0.2%).</p>}
    </section>
  );
}
export function Stretches({ items, focus, onFocus, minGap }: { items: Stretch[]; focus: FocusRange | null; onFocus: (r: FocusRange | null) => void; minGap: number }) {
  return (
    <section className="panel" aria-label="Worst stretches" data-testid="stretches">
      <h2>Worst stretches (≥ {minGap} min)</h2>
      {items.length === 0 ? <p className="small">No stretch reaches {minGap} min for this filter.</p> : (
        <ol className="stretches">
          {items.slice(0, 10).map((s, i) => {
            const r: FocusRange = { dir: s.dir, km_from: s.km_from, km_to: s.km_to };
            const on = sameRange(focus, r);
            return (
              <li key={`${s.dir}${s.km_from}`}>
                <button type="button" aria-pressed={on} onClick={() => onFocus(on ? null : r)}>
                  <span className="rank">{i + 1}</span>
                  <span><b className="num">Km {s.km_from}–{s.km_to}</b> · {s.dir === 'F' ? 'Forward' : 'Reverse'} · <span className="num">{s.length_km} km</span><br />
                    <span className="small">worst <b className="num">{s.max_gap_min} min</b> · mean <span className="num">{s.mean_gap_min} min</span></span></span>
                </button>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
