// OWNER: M2. Normative algorithm: docs/02_ARCHITECTURE.md section 9.3.
// Mirrors pipeline/select.py exactly; must match contracts/vectors/select.json.
// Pure and deterministic: no I/O, never mutates inputs, never fabricates routes.
import type {
  Capability,
  Colour,
  PackPoint,
  Period,
  PlanLeg,
  SelectInput,
  SelectReason,
  SelectResult,
  StabiliseOption,
  SkippedHospital,
} from './types';
import { SelectionInputError } from './errors';
import {
  findActiveException,
  normaliseExceptions,
  type NormalisedException,
} from './exceptions';
import { isObject, requireFiniteNonNegative, type JsonObject } from './validation';

export { SelectionInputError } from './errors';

const VALID_COLOURS: ReadonlySet<string> = new Set(['red', 'yellow', 'green']);
const VALID_LEVELS: ReadonlySet<number> = new Set([1, 2, 3]);
const VALID_OWNERSHIPS: ReadonlySet<string> = new Set(['gov', 'private']);

type Level = 1 | 2 | 3;
type Ownership = 'gov' | 'private';

interface CandidateRecord {
  id: string;
  baseSeconds: number;
  metres: number;
  level: Level;
  ownership: Ownership;
}

interface ScoredCandidate extends CandidateRecord {
  seconds: number;
}

function roundHalfAwaySeconds(value: number): number {
  requireFiniteNonNegative(value, 'duration');
  const lower = Math.floor(value);
  // Matches Python's exact half-away check and JS Math.round for non-negative values.
  return value - lower >= 0.5 ? lower + 1 : lower;
}

function requireLevel(value: unknown, name: string): Level {
  if (typeof value !== 'number' || !Number.isInteger(value) || !VALID_LEVELS.has(value)) {
    throw new SelectionInputError(`${name} must be one of 1, 2, 3`);
  }
  return value as Level;
}

function requireLevels(value: unknown, name: string): Set<Level> {
  if (!Array.isArray(value)) {
    throw new SelectionInputError(`${name} must be a sequence of levels`);
  }
  return new Set(value.map((level) => requireLevel(level, name)));
}

function readRequiredCapabilities(rules: JsonObject, colour: string): Set<Capability> {
  const requiredAll = rules.required_capabilities;
  if (!isObject(requiredAll)) {
    throw new SelectionInputError('rules.required_capabilities must be an object');
  }
  const required = requiredAll[colour];
  if (!Array.isArray(required)) {
    throw new SelectionInputError(
      `rules.required_capabilities.${colour} must be a sequence`,
    );
  }
  const capabilities = new Set<Capability>();
  for (const capability of required) {
    if (typeof capability !== 'string' || capability === '') {
      throw new SelectionInputError(
        `rules.required_capabilities.${colour} must contain non-empty strings`,
      );
    }
    capabilities.add(capability as Capability);
  }
  return capabilities;
}

function destinationRules(rules: JsonObject): JsonObject {
  const destination = rules.destination;
  if (!isObject(destination)) {
    throw new SelectionInputError('rules.destination must be an object');
  }
  return destination;
}

function redRules(rules: JsonObject): {
  definitiveLevel: Level;
  stabiliseLevels: Set<Level>;
} {
  const red = destinationRules(rules).red;
  if (!isObject(red)) {
    throw new SelectionInputError('rules.destination.red must be an object');
  }
  return {
    definitiveLevel: requireLevel(
      red.definitive_level,
      'rules.destination.red.definitive_level',
    ),
    stabiliseLevels: requireLevels(
      red.stabilise_levels,
      'rules.destination.red.stabilise_levels',
    ),
  };
}

function preferredRules(
  rules: JsonObject,
  colour: string,
): { ownership: Ownership; levels: Set<Level> } {
  const colourRules = destinationRules(rules)[colour];
  if (!isObject(colourRules)) {
    throw new SelectionInputError(`rules.destination.${colour} must be an object`);
  }
  const prefer = colourRules.prefer;
  if (!isObject(prefer)) {
    throw new SelectionInputError(`rules.destination.${colour}.prefer must be an object`);
  }
  const ownership = prefer.ownership;
  if (typeof ownership !== 'string' || !VALID_OWNERSHIPS.has(ownership)) {
    throw new SelectionInputError(
      `rules.destination.${colour}.prefer.ownership must be 'gov' or 'private'`,
    );
  }
  return {
    ownership: ownership as Ownership,
    levels: requireLevels(prefer.levels, `rules.destination.${colour}.prefer.levels`),
  };
}

function normaliseCandidates(cands: unknown, hospitals: JsonObject): CandidateRecord[] {
  if (!Array.isArray(cands)) {
    throw new SelectionInputError('point.cands must be a sequence');
  }
  const records: CandidateRecord[] = [];
  const seen = new Set<string>();
  cands.forEach((candidate, index) => {
    if (!Array.isArray(candidate) || candidate.length !== 3) {
      throw new SelectionInputError(
        `point.cands[${index}] must be [hospital_id, seconds, metres]`,
      );
    }
    const [hospitalId, baseSeconds, metres] = candidate;
    if (typeof hospitalId !== 'string' || hospitalId === '') {
      throw new SelectionInputError(
        `point.cands[${index}] hospital_id must be a non-empty string`,
      );
    }
    if (seen.has(hospitalId)) {
      throw new SelectionInputError(`duplicate candidate hospital ${JSON.stringify(hospitalId)}`);
    }
    seen.add(hospitalId);
    const base = requireFiniteNonNegative(baseSeconds, `point.cands[${index}] base seconds`);
    const dist = requireFiniteNonNegative(metres, `point.cands[${index}] metres`);
    const hospital = hospitals[hospitalId];
    if (!isObject(hospital)) {
      throw new SelectionInputError(
        `candidate references missing hospital ${JSON.stringify(hospitalId)}`,
      );
    }
    const level = requireLevel(hospital.level, `hospitals[${JSON.stringify(hospitalId)}].level`);
    const ownership = hospital.ownership;
    if (typeof ownership !== 'string' || !VALID_OWNERSHIPS.has(ownership)) {
      throw new SelectionInputError(
        `hospitals[${JSON.stringify(hospitalId)}].ownership must be 'gov' or 'private'`,
      );
    }
    records.push({
      id: hospitalId,
      baseSeconds: base,
      metres: dist,
      level,
      ownership: ownership as Ownership,
    });
  });
  return records;
}

function speedMultiplier(pack: JsonObject, period: unknown): number {
  if (period !== 'day' && period !== 'night') {
    throw new SelectionInputError("period must be 'day' or 'night'");
  }
  const speed = pack.speed;
  if (!isObject(speed)) {
    throw new SelectionInputError('pack.speed must be an object');
  }
  const multiplier = speed[period];
  if (
    typeof multiplier !== 'number' ||
    !Number.isFinite(multiplier) ||
    multiplier <= 0
  ) {
    throw new SelectionInputError(`pack.speed.${period} must be a finite positive number`);
  }
  return multiplier;
}

function first(
  candidates: readonly ScoredCandidate[],
  filters: {
    levels?: ReadonlySet<Level>;
    ownership?: Ownership;
    maxMetres?: number;
  } = {},
): ScoredCandidate | undefined {
  return candidates.find(
    (candidate) =>
      (!filters.levels || filters.levels.has(candidate.level)) &&
      (!filters.ownership || candidate.ownership === filters.ownership) &&
      (filters.maxMetres === undefined || candidate.metres <= filters.maxMetres),
  );
}

function buildLegs(
  plan: readonly ScoredCandidate[],
  pack: JsonObject,
  multiplier: number,
): PlanLeg[] {
  return plan.map((candidate, index) => {
    if (index === 0) {
      return {
        hospital_id: candidate.id,
        seconds: candidate.seconds,
        metres: candidate.metres,
        from: null,
      };
    }
    const origin = plan[0].id;
    const h2h = pack.h2h;
    if (!isObject(h2h)) {
      throw new SelectionInputError('pack.h2h must be an object when a second leg is required');
    }
    const routes = h2h[origin];
    if (!isObject(routes) || !(candidate.id in routes)) {
      throw new SelectionInputError(
        `missing h2h route from ${JSON.stringify(origin)} to ${JSON.stringify(candidate.id)}`,
      );
    }
    const route = routes[candidate.id];
    if (!Array.isArray(route) || route.length !== 2) {
      throw new SelectionInputError(
        `h2h route from ${JSON.stringify(origin)} to ${JSON.stringify(candidate.id)} must be [seconds, metres]`,
      );
    }
    const [rawSeconds, metres] = route;
    const seconds = roundHalfAwaySeconds(
      requireFiniteNonNegative(
        rawSeconds,
        `h2h route from ${JSON.stringify(origin)} to ${JSON.stringify(candidate.id)} seconds`,
      ) * multiplier,
    );
    const distance = requireFiniteNonNegative(
      metres,
      `h2h route from ${JSON.stringify(origin)} to ${JSON.stringify(candidate.id)} metres`,
    );
    return {
      hospital_id: candidate.id,
      seconds,
      metres: distance,
      from: origin,
    };
  });
}

/**
 * Select a hospital destination plan for a demand point.
 *
 * Mirrors `pipeline/select.py` and the frozen contract in
 * `docs/02_ARCHITECTURE.md` sections 9.2 and 9.3. Thresholds, destination
 * preferences, required capabilities and speed multipliers are read from the
 * supplied pack. Throws `SelectionInputError` for invalid or incomplete input
 * (including missing/invalid required second-leg routes); routes are never
 * fabricated and inputs are never mutated.
 */
export function select(input: SelectInput): SelectResult {
  if (!isObject(input)) {
    throw new SelectionInputError('input must be an object');
  }
  const { colour, point, pack, exceptions, now, period } = input;
  if (typeof colour !== 'string' || !VALID_COLOURS.has(colour)) {
    throw new SelectionInputError("colour must be 'red', 'yellow' or 'green'");
  }
  if (!isObject(point)) {
    throw new SelectionInputError('point must be an object');
  }
  if (!isObject(pack)) {
    throw new SelectionInputError('pack must be an object');
  }

  const multiplier = speedMultiplier(pack, period);
  const { nowMs, exceptions: normalisedExceptions } = normaliseExceptions(exceptions, now);

  const rules = pack.rules;
  if (!isObject(rules)) {
    throw new SelectionInputError('pack.rules must be an object');
  }
  const requiredCapabilities = readRequiredCapabilities(rules, colour);
  const hospitals = pack.hospitals;
  if (!isObject(hospitals)) {
    throw new SelectionInputError('pack.hospitals must be an object');
  }

  const candidates = normaliseCandidates(point.cands, hospitals);
  const okCandidates: CandidateRecord[] = [];
  const skipped: SkippedHospital[] = [];
  for (const candidate of candidates) {
    const hit: NormalisedException | undefined = findActiveException(
      candidate.id,
      requiredCapabilities,
      normalisedExceptions,
      nowMs,
    );
    if (hit) {
      skipped.push({
        hospital_id: candidate.id,
        capability: hit.capability,
        until_ts: hit.until_ts,
      });
    } else {
      okCandidates.push(candidate);
    }
  }

  const ok: ScoredCandidate[] = okCandidates.map((candidate) => ({
    ...candidate,
    seconds: roundHalfAwaySeconds(candidate.baseSeconds * multiplier),
  }));
  ok.sort(
    (a, b) =>
      a.seconds - b.seconds ||
      Number(a.ownership !== 'gov') - Number(b.ownership !== 'gov') ||
      a.level - b.level ||
      (a.id < b.id ? -1 : a.id > b.id ? 1 : 0),
  );

  let plan: ScoredCandidate[] = [];
  let reason: SelectReason = 'NONE';

  let stabilise: StabiliseOption | null = null;
  if (colour === 'red') {
    const { definitiveLevel, stabiliseLevels } = redRules(rules);
    const definitive = new Set<Level>([definitiveLevel]);
    // Primary: nearest Level 1 by road estimate. A stabilise hospital reached
    // sooner is reported as an option only; it is never selected here.
    const l1 = first(ok, { levels: definitive });
    const stab = first(ok, { levels: stabiliseLevels });
    if (l1) {
      plan = [l1];
      reason = 'L1_NEAREST';
      if (stab && stab.seconds < l1.seconds) {
        // Build the transfer leg through the same validated path as any second leg.
        const [stabLeg, transferLeg] = buildLegs([stab, l1], pack, multiplier);
        stabilise = {
          hospital_id: stab.id,
          seconds: stabLeg.seconds,
          metres: stabLeg.metres,
          from: null,
          status: 'requires_protocol',
          transfer: transferLeg,
        };
      }
    } else if (stab) {
      // Fallback only when no Level 1 candidate exists at all.
      plan = [stab];
      reason = 'NO_L1_FOUND';
    }
  } else {
    const { ownership, levels } = preferredRules(rules, colour);
    const pick =
      first(ok, { levels, ownership }) ??
      first(ok, { ownership }) ??
      first(ok);
    if (pick) {
      plan = [pick];
      reason = 'PREFERRED';
    }
  }

  const planIds = new Set(plan.map((candidate) => candidate.id));
  const alternatives = ok
    .filter((candidate) => !planIds.has(candidate.id))
    .slice(0, 2)
    .map((candidate) => candidate.id);
  const legs = buildLegs(plan, pack, multiplier);
  return { plan: legs, alternatives, reason, skipped, stabilise_option: stabilise };
}
