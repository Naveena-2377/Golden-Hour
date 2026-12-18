// OWNER: M4. Offline dev data: contracts/fixtures/gaps.sample.geojson (synthetic, red/day only). Other filters return an honest empty set, never invented numbers.
import raw from '../../../../../contracts/fixtures/gaps.sample.geojson?raw';
import type { GapCollection } from '../../../../../contracts/api.types';
import type { GapQuery } from '../client';
import { summarise } from '../../features/gapmap/gapMath';

export function mockGaps(q: GapQuery): GapCollection {
  const f = JSON.parse(raw) as GapCollection;
  const match = q.category === f.summary.category && q.period === f.summary.period;
  const features = match ? f.features.filter((x) => q.dir === 'both' || x.properties.dir === q.dir) : [];
  return { ...f, features, summary: match ? summarise(features, { corridor: f.summary.corridor, category: q.category, period: q.period }) : summarise([], { corridor: f.summary.corridor, category: q.category, period: q.period }) };
}
