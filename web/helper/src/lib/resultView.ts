// OWNER: M4. Pure view-model for the Result screen. All decisions come from `engine` (we never re-implement select/triage).
import { currentPeriod, select, type ApiException, type Colour, type Pack, type PackHospital, type PackPoint, type Period, type SelectReason, type SkippedHospital } from 'engine';
import { daysSince, kmFromMetres, minutesFromSeconds } from './time';

export interface LegView { id: string; hospital: PackHospital; seconds: number; metres: number; minutes: number; km: string; stage: 0 | 1 | 2; stale: boolean }
export interface ResultView {
  colour: Colour; reason: SelectReason; none: boolean; staged: boolean;
  legs: LegView[]; alternatives: LegView[]; skipped: SkippedHospital[]; period: Period; decisionMs: number;
}

export function buildResultView(a: { pack: Pack; exceptions: ApiException[]; point: PackPoint; colour: Colour; now: Date }): ResultView {
  const { pack, exceptions, point, colour, now } = a;
  const period = currentPeriod(pack, now);
  const t0 = performance.now();
  const res = select({ colour, point, pack, exceptions, now: now.toISOString(), period });
  const decisionMs = performance.now() - t0;
  const stale = (h: PackHospital) => daysSince(h.source_date, now) > pack.rules.thresholds.stale_data_days;
  const view = (id: string, seconds: number, metres: number, stage: 0 | 1 | 2): LegView => {
    const hospital = pack.hospitals[id];
    return { id, hospital, seconds, metres, minutes: minutesFromSeconds(seconds), km: kmFromMetres(metres), stage, stale: stale(hospital) };
  };
  const staged = res.plan.length > 1 || res.reason === 'NO_L1_FOUND';
  const legs = res.plan.map((l, i) => view(l.hospital_id, l.seconds, l.metres, staged ? ((i + 1) as 1 | 2) : 0));
  const mult = pack.speed[period];
  // An alternative without a candidate row or a pack record is dropped, never shown with guessed values.
  const alternatives: LegView[] = [];
  for (const id of res.alternatives) {
    const c = point.cands.find((x) => x[0] === id);
    if (!c || !pack.hospitals[id]) continue;
    alternatives.push(view(id, Math.round(c[1] * mult), c[2], 0));
  }
  return { colour, reason: res.reason, none: res.reason === 'NONE' || legs.length === 0, staged, legs, alternatives, skipped: res.skipped, period, decisionMs };
}

/** "Not sure which side": choose the suggestion whose worst-case time from either direction is smaller. Needs M2 confirmation. */
export function pickSaferPoint(a: { pack: Pack; exceptions: ApiException[]; colour: Colour; now: Date; p1: PackPoint; p2: PackPoint }): PackPoint {
  const { p1, p2 } = a;
  const secs = (p: PackPoint, id: string) => { const c = p.cands.find((x) => x[0] === id); return c ? c[1] : Infinity; };
  const dest = (p: PackPoint) => buildResultView({ ...a, point: p }).legs[0]?.id;
  const d1 = dest(p1), d2 = dest(p2);
  const worst = (d?: string) => (d ? Math.max(secs(p1, d), secs(p2, d)) : Infinity);
  return worst(d2) < worst(d1) ? p2 : p1;
}
