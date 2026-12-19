// OWNER: M2. docs/02_ARCHITECTURE.md section 9.4. M2-04a direction-aware snapping.
//
// Pure and deterministic: no I/O, no network, no clock access and no mutation of
// the supplied pack/position. Invalid input is rejected with SelectionInputError
// so the caller can distinguish bad data from a valid manual/off-coverage result.
import type { Dir, Pack, PackPoint, Period, SnapResult } from './types';
import { SelectionInputError } from './errors';
import { isObject, requireFiniteNonNegative } from './validation';

export { SelectionInputError } from './errors';

const EARTH_RADIUS_M = 6371000;

/** km values closer than this are treated as the same demand-point location. */
const SAME_KM_EPSILON = 1e-6;

/** A heading must be within 60 degrees of a corridor axis to choose a direction. */
const MAX_AXIS_ANGLE_DEG = 60;
const ANGLE_EPSILON_DEG = 1e-9;

const HHMM_PATTERN = /^([01]\d|2[0-3]):([0-5]\d)$/;

function rad(degrees: number): number {
  return (degrees * Math.PI) / 180;
}

/** Great-circle distance in metres between two WGS-84 coordinates. */
export function haversine(aLat: number, aLon: number, bLat: number, bLon: number): number {
  const dLat = rad(bLat - aLat);
  const dLon = rad(bLon - aLon);
  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(rad(aLat)) * Math.cos(rad(bLat)) * Math.sin(dLon / 2) ** 2;
  // Clamp tiny floating-point overshoot (e.g. antipodal points) to keep asin finite.
  return 2 * EARTH_RADIUS_M * Math.asin(Math.min(1, Math.sqrt(h)));
}

function objectAt(value: unknown, name: string): Record<string, unknown> {
  if (!isObject(value)) throw new SelectionInputError(`${name} must be an object`);
  return value;
}

function requireLatitude(value: unknown, name: string): number {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < -90 || value > 90) {
    throw new SelectionInputError(`${name} must be a finite latitude in [-90, 90]`);
  }
  return value;
}

function requireLongitude(value: unknown, name: string): number {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < -180 || value > 180) {
    throw new SelectionInputError(`${name} must be a finite longitude in [-180, 180]`);
  }
  return value;
}

function normaliseDegrees(value: number): number {
  return ((value % 360) + 360) % 360;
}

function readHeading(value: unknown): number | null {
  if (value === undefined || value === null) return null;
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new SelectionInputError('heading must be a finite number, null or undefined');
  }
  return normaliseDegrees(value);
}

interface Thresholds {
  gpsMaxErrorM: number;
  offCorridorM: number;
}

function readThresholds(pack: Pack): Thresholds {
  const packObject = objectAt(pack, 'pack');
  const rules = objectAt(packObject.rules, 'pack.rules');
  const thresholds = objectAt(rules.thresholds, 'pack.rules.thresholds');
  return {
    gpsMaxErrorM: requireFiniteNonNegative(
      thresholds.gps_max_error_m,
      'pack.rules.thresholds.gps_max_error_m',
    ),
    offCorridorM: requireFiniteNonNegative(
      thresholds.off_corridor_m,
      'pack.rules.thresholds.off_corridor_m',
    ),
  };
}

function readPoint(value: unknown, index: number): PackPoint {
  const point = objectAt(value, `pack.points[${index}]`);
  if (typeof point.id !== 'string' || point.id === '') {
    throw new SelectionInputError(`pack.points[${index}].id must be a non-empty string`);
  }
  if (typeof point.km !== 'number' || !Number.isFinite(point.km)) {
    throw new SelectionInputError(`pack.points[${index}].km must be a finite number`);
  }
  if (point.dir !== 'F' && point.dir !== 'R') {
    throw new SelectionInputError(`pack.points[${index}].dir must be 'F' or 'R'`);
  }
  requireLatitude(point.lat, `pack.points[${index}].lat`);
  requireLongitude(point.lon, `pack.points[${index}].lon`);
  return value as unknown as PackPoint;
}

function readPoints(pack: Pack): PackPoint[] {
  const packObject = objectAt(pack, 'pack');
  if (!Array.isArray(packObject.points)) {
    throw new SelectionInputError('pack.points must be a sequence');
  }
  return packObject.points.map((value, index) => readPoint(value, index));
}

interface Position {
  lat: number;
  lon: number;
  accuracy_m: number;
}

function readPosition(value: unknown): Position {
  const position = objectAt(value, 'pos');
  return {
    lat: requireLatitude(position.lat, 'pos.lat'),
    lon: requireLongitude(position.lon, 'pos.lon'),
    accuracy_m: requireFiniteNonNegative(position.accuracy_m, 'pos.accuracy_m'),
  };
}

interface Candidate {
  point: PackPoint;
  distance: number;
}

function compareCandidates(a: Candidate, b: Candidate): number {
  if (a.distance !== b.distance) return a.distance - b.distance;
  if (a.point.dir !== b.point.dir) return a.point.dir === 'F' ? -1 : 1;
  return a.point.id < b.point.id ? -1 : a.point.id > b.point.id ? 1 : 0;
}

function nearestCandidate(
  points: readonly PackPoint[],
  lat: number,
  lon: number,
  filter?: (point: PackPoint) => boolean,
): Candidate | undefined {
  let best: Candidate | undefined;
  for (const point of points) {
    if (filter && !filter(point)) continue;
    const candidate = { point, distance: haversine(lat, lon, point.lat, point.lon) };
    if (!best || compareCandidates(candidate, best) < 0) best = candidate;
  }
  return best;
}

function compareDirectionThenId(a: PackPoint, b: PackPoint): number {
  if (a.dir !== b.dir) return a.dir === 'F' ? -1 : 1;
  return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
}

/**
 * Bearing from `from` to `to` in degrees clockwise from true north, or null when
 * the two coordinates are identical (bearing undefined).
 */
function bearingDegrees(from: PackPoint, to: PackPoint): number | null {
  const dLon = rad(to.lon - from.lon);
  const y = Math.sin(dLon) * Math.cos(rad(to.lat));
  const x =
    Math.cos(rad(from.lat)) * Math.sin(rad(to.lat)) -
    Math.sin(rad(from.lat)) * Math.cos(rad(to.lat)) * Math.cos(dLon);
  if (y === 0 && x === 0) return null;
  return normaliseDegrees((Math.atan2(y, x) * 180) / Math.PI);
}

/**
 * Forward corridor tangent at a kilometre: the bearing of increasing km.
 *
 * The pack carries no geometry, so this reconstructs a local tangent from the
 * nearest lower/higher-kilometre point coordinates. One representative per km is
 * used (F first, then id) to keep the result deterministic. Sparse packs fall
 * back to the single available neighbour; a pack with fewer than two distinct km
 * values has no derivable direction.
 */
function forwardBearingAt(points: readonly PackPoint[], targetKm: number): number | null {
  const sorted = [...points].sort(
    (a, b) => a.km - b.km || compareDirectionThenId(a, b),
  );
  const representatives: PackPoint[] = [];
  for (const point of sorted) {
    const last = representatives[representatives.length - 1];
    if (!last || Math.abs(point.km - last.km) > SAME_KM_EPSILON) {
      representatives.push(point);
    }
  }
  if (representatives.length < 2) return null;

  let targetIndex = representatives.findIndex(
    (point) => Math.abs(point.km - targetKm) <= SAME_KM_EPSILON,
  );
  if (targetIndex < 0) {
    targetIndex = 0;
    let bestDistance = Infinity;
    for (let index = 0; index < representatives.length; index += 1) {
      const distance = Math.abs(representatives[index].km - targetKm);
      if (distance < bestDistance) {
        bestDistance = distance;
        targetIndex = index;
      }
    }
  }

  const target = representatives[targetIndex];
  const lower = targetIndex > 0 ? representatives[targetIndex - 1] : undefined;
  const upper =
    targetIndex < representatives.length - 1 ? representatives[targetIndex + 1] : undefined;

  if (lower && upper) {
    const chord = bearingDegrees(lower, upper);
    if (chord !== null) return chord;
  }
  if (target && upper) {
    const ahead = bearingDegrees(target, upper);
    if (ahead !== null) return ahead;
  }
  if (lower && target) {
    const behind = bearingDegrees(lower, target);
    if (behind !== null) return behind;
  }
  return null;
}

/** Signed circular difference a-b in [-180, 180). */
function angularDifference(a: number, b: number): number {
  return ((((a - b + 180) % 360) + 360) % 360) - 180;
}

/**
 * Resolve a heading against the local forward corridor axis.
 *
 * Returns 'F' for headings within 60 degrees of increasing km, 'R' for headings
 * within 60 degrees of decreasing km, and null when the heading is perpendicular,
 * weak, missing, or the tangent cannot be derived. Null means "do not guess".
 */
function chooseDirection(
  points: readonly PackPoint[],
  nearestKm: number,
  heading: number | null,
): Dir | null {
  if (heading === null) return null;
  const forwardAxis = forwardBearingAt(points, nearestKm);
  if (forwardAxis === null) return null;

  const delta = Math.abs(angularDifference(heading, forwardAxis));
  if (delta <= MAX_AXIS_ANGLE_DEG + ANGLE_EPSILON_DEG) return 'F';
  if (delta >= 180 - MAX_AXIS_ANGLE_DEG - ANGLE_EPSILON_DEG) return 'R';
  return null;
}

function hasDirectionAtKm(points: readonly PackPoint[], km: number, dir: Dir): boolean {
  return points.some(
    (point) => point.dir === dir && Math.abs(point.km - km) <= SAME_KM_EPSILON,
  );
}

/**
 * Snap a GPS position to the nearest supported directional demand point.
 *
 * Outcomes:
 * - `need_manual` when accuracy exceeds the pack threshold, when a clear heading
 *   selects a direction with no supported point nearby, or when the direction
 *   cannot be resolved safely.
 * - `off_coverage` when the pack is empty or the nearest point is outside the
 *   configured off-corridor threshold.
 * - `fixed` otherwise. When both F and R points exist at the nearest km and the
 *   heading is unavailable/ambiguous, `ambiguous_direction` is set so the UI can
 *   ask which carriageway the user is on. The returned point is deterministic
 *   (nearest distance, then F before id) and is not a claim about carriageway.
 */
export function snapToPoint(
  pack: Pack,
  pos: { lat: number; lon: number; accuracy_m: number },
  heading?: number | null,
): SnapResult {
  const thresholds = readThresholds(pack);
  const points = readPoints(pack);
  const position = readPosition(pos);
  const normalisedHeading = readHeading(heading);

  if (position.accuracy_m > thresholds.gpsMaxErrorM) return { status: 'need_manual' };
  if (points.length === 0) return { status: 'off_coverage' };

  const nearest = nearestCandidate(points, position.lat, position.lon);
  if (!nearest) return { status: 'off_coverage' };
  if (nearest.distance > thresholds.offCorridorM) {
    return { status: 'off_coverage', distance_m: nearest.distance };
  }

  const chosenDirection = chooseDirection(points, nearest.point.km, normalisedHeading);
  if (chosenDirection !== null) {
    const directional = nearestCandidate(
      points,
      position.lat,
      position.lon,
      (point) => point.dir === chosenDirection,
    );
    // Never substitute the opposite carriageway. If the chosen direction has no
    // supported point within corridor tolerance, ask for a kilometre marker.
    if (!directional || directional.distance > thresholds.offCorridorM) {
      return { status: 'need_manual' };
    }
    return {
      status: 'fixed',
      point: directional.point,
      distance_m: directional.distance,
    };
  }

  const hasForward = hasDirectionAtKm(points, nearest.point.km, 'F');
  const hasReverse = hasDirectionAtKm(points, nearest.point.km, 'R');
  if (hasForward && hasReverse) {
    return {
      status: 'fixed',
      point: nearest.point,
      distance_m: nearest.distance,
      ambiguous_direction: true,
    };
  }
  return { status: 'fixed', point: nearest.point, distance_m: nearest.distance };
}

function readClockMinutes(value: unknown, name: string): number {
  if (typeof value !== 'string' || !HHMM_PATTERN.test(value)) {
    throw new SelectionInputError(`${name} must be a time in HH:MM (00:00-23:59)`);
  }
  const [hours, minutes] = value.split(':').map(Number);
  return hours * 60 + minutes;
}

/**
 * Day/night period from local device time and the pack's `night_from`/`night_to`.
 *
 * The night interval is `[night_from, night_to)`. Intervals crossing midnight
 * (`from > to`) are supported; equal endpoints mean night never applies. Malformed
 * configuration or an invalid Date is rejected with SelectionInputError.
 */
export function currentPeriod(pack: Pack, nowLocal: Date): Period {
  if (!(nowLocal instanceof Date) || !Number.isFinite(nowLocal.getTime())) {
    throw new SelectionInputError('nowLocal must be a valid Date');
  }
  const packObject = objectAt(pack, 'pack');
  const speed = objectAt(packObject.speed, 'pack.speed');
  const from = readClockMinutes(speed.night_from, 'pack.speed.night_from');
  const to = readClockMinutes(speed.night_to, 'pack.speed.night_to');
  const minutes = nowLocal.getHours() * 60 + nowLocal.getMinutes();

  if (from === to) return 'day';
  const night =
    from > to ? minutes >= from || minutes < to : minutes >= from && minutes < to;
  return night ? 'night' : 'day';
}
