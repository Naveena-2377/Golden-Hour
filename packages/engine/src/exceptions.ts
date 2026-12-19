// OWNER: M2. docs/02_ARCHITECTURE.md section 9.2
import type { ApiException, Capability, Cand } from './types';
import { SelectionInputError } from './errors';
import { isObject } from './validation';

export interface NormalisedException {
  hospital_id: string;
  capability: Capability;
  from_ms: number;
  until_ms: number;
  until_ts: string;
}

export interface NormalisedExceptions {
  nowMs: number;
  exceptions: NormalisedException[];
}

const ISO_TIMESTAMP =
  /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$/i;

/** Parse an ISO 8601 timestamp to UTC epoch milliseconds. */
function parseUtcTimestamp(value: unknown, name: string): number {
  if (typeof value !== 'string' || value.trim() === '') {
    throw new SelectionInputError(`${name} must be an ISO 8601 timestamp string`);
  }
  let text = value.trim();
  if (!ISO_TIMESTAMP.test(text)) {
    throw new SelectionInputError(`${name} is not a valid ISO 8601 timestamp: ${JSON.stringify(value)}`);
  }
  text = text.replace(' ', 'T').replace(/z$/i, 'Z');
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(text);
  if (!hasZone) {
    text = text.includes('T') ? `${text}Z` : `${text}T00:00:00Z`;
  }
  text = text.replace(/([+-]\d{2})(\d{2})$/, '$1:$2');
  const ms = Date.parse(text);
  if (Number.isNaN(ms)) {
    throw new SelectionInputError(`${name} is not a valid ISO 8601 timestamp: ${JSON.stringify(value)}`);
  }
  return ms;
}

/**
 * Validate exceptions and `now`, returning UTC-normalised records.
 * Original `until_ts` strings are preserved for the skipped-hospital result.
 * Neither input object is mutated.
 */
export function normaliseExceptions(exceptions: unknown, now: unknown): NormalisedExceptions {
  const nowMs = parseUtcTimestamp(now, 'now');
  if (!Array.isArray(exceptions)) {
    throw new SelectionInputError('exceptions must be a sequence');
  }
  const normalised: NormalisedException[] = exceptions.map((exc, index) => {
    if (!isObject(exc)) {
      throw new SelectionInputError(`exceptions[${index}] must be an object`);
    }
    const hospitalId = exc.hospital_id;
    const capability = exc.capability;
    const untilRaw = exc.until_ts;
    if (typeof hospitalId !== 'string' || hospitalId === '') {
      throw new SelectionInputError(`exceptions[${index}].hospital_id must be a non-empty string`);
    }
    if (typeof capability !== 'string' || capability === '') {
      throw new SelectionInputError(`exceptions[${index}].capability must be a non-empty string`);
    }
    const fromMs = parseUtcTimestamp(exc.from_ts, `exceptions[${index}].from_ts`);
    const untilMs = parseUtcTimestamp(untilRaw, `exceptions[${index}].until_ts`);
    if (untilMs <= fromMs) {
      throw new SelectionInputError(`exceptions[${index}].until_ts must be after from_ts`);
    }
    return {
      hospital_id: hospitalId,
      capability: capability as Capability,
      from_ms: fromMs,
      until_ms: untilMs,
      until_ts: untilRaw as string,
    };
  });
  return { nowMs, exceptions: normalised };
}

/** Return the first active exception matching a hospital and required capability. */
export function findActiveException(
  hospitalId: string,
  required: ReadonlySet<Capability>,
  exceptions: readonly NormalisedException[],
  nowMs: number,
): NormalisedException | undefined {
  return exceptions.find(
    (e) =>
      e.hospital_id === hospitalId &&
      required.has(e.capability) &&
      e.from_ms <= nowMs &&
      nowMs < e.until_ms,
  );
}

/**
 * Filter candidates using active capability exceptions.
 *
 * Pure and deterministic: no network, clock, cache or storage access. The
 * caller supplies `exceptions` and `now` (M4 owns downloading/caching and the
 * device clock; M3 owns exception creation/distribution). Absence of an
 * exception never proves capability availability. Inputs are not mutated.
 *
 * An exception is active when `from_ts <= now < until_ts` and applies only
 * when its capability is in `required`. The first active matching exception
 * for a candidate is reported in `skipped`; candidate iteration order is
 * preserved.
 */
export function splitByException(
  cands: Cand[],
  required: Capability[],
  exceptions: ApiException[],
  now: string,
): {
  ok: Cand[];
  skipped: { hospital_id: string; capability: Capability; until_ts: string }[];
} {
  const { nowMs, exceptions: normalised } = normaliseExceptions(exceptions, now);
  const requiredSet = new Set(required);
  const ok: Cand[] = [];
  const skipped: { hospital_id: string; capability: Capability; until_ts: string }[] = [];
  for (const c of cands) {
    const hit = findActiveException(c[0], requiredSet, normalised, nowMs);
    if (hit) {
      skipped.push({ hospital_id: c[0], capability: hit.capability, until_ts: hit.until_ts });
    } else {
      ok.push(c);
    }
  }
  return { ok, skipped };
}
