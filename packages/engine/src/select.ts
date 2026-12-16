// OWNER: M2. Normative algorithm: docs/02_ARCHITECTURE.md section 9.3. Must match contracts/vectors/select.json.
import type { PlanLeg, SelectInput, SelectResult, SelectReason } from './types';
import { splitByException } from './exceptions';

interface C { id: string; seconds: number; metres: number; level: number; ownership: string }

export function select(input: SelectInput): SelectResult {
  const { colour, point, pack, exceptions, now, period } = input;
  const mult = pack.speed[period];
  const { ok: okCands, skipped } = splitByException(point.cands, pack.rules.required_capabilities[colour], exceptions, now);

  const ok: C[] = okCands.map(([id, sec, m]) => ({
    id, seconds: Math.round(sec * mult), metres: m,
    level: pack.hospitals[id].level, ownership: pack.hospitals[id].ownership,
  }));
  ok.sort((a, b) =>
    a.seconds - b.seconds ||
    Number(a.ownership !== 'gov') - Number(b.ownership !== 'gov') ||
    a.level - b.level ||
    (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));

  const first = (o: { level?: number[]; ownership?: string; maxMetres?: number } = {}) =>
    ok.find((c) =>
      (!o.level || o.level.includes(c.level)) &&
      (!o.ownership || c.ownership === o.ownership) &&
      (o.maxMetres === undefined || c.metres <= o.maxMetres));

  let plan: C[] = [];
  let reason: SelectReason = 'NONE';
  if (colour === 'red') {
    const near = first({ level: [1], maxMetres: pack.rules.thresholds.red_l1_max_km * 1000 });
    const l1 = near ?? first({ level: [1] });
    const stab = first({ level: [2, 3] });
    if (near) { plan = [near]; reason = 'L1_WITHIN_RANGE'; }
    else if (stab && (!l1 || stab.seconds < l1.seconds)) {
      plan = l1 ? [stab, l1] : [stab];
      reason = l1 ? 'STABILISE_FIRST' : 'NO_L1_FOUND';
    } else if (l1) { plan = [l1]; reason = 'L1_NO_NEARER_OPTION'; }
  } else {
    const levels = colour === 'yellow' ? [2, 3] : [1, 2, 3];
    const pick = first({ level: levels, ownership: 'gov' }) ?? first({ ownership: 'gov' }) ?? first();
    if (pick) { plan = [pick]; reason = 'PREFERRED'; }
  }

  const alternatives = ok.filter((c) => !plan.includes(c)).slice(0, 2).map((c) => c.id);
  const legs: PlanLeg[] = plan.map((c, i) => {
    if (i === 0) return { hospital_id: c.id, seconds: c.seconds, metres: c.metres, from: null };
    const [s, m] = pack.h2h[plan[0].id][c.id];
    return { hospital_id: c.id, seconds: Math.round(s * mult), metres: m, from: plan[0].id };
  });
  return { plan: legs, alternatives, reason, skipped };
}
