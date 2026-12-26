// Recommended care rules: the Recommended badge needs candidates_found, ETA is red only for a road estimate,
// and the "Why this hospital?" list shows only documented facts.
import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, it, expect } from 'vitest';
import type { Answers, Pack, PackPoint } from 'engine';
import { referralOf, recommendedFor } from '../src/lib/referral';
import { isRoadEta, isPackEta, etaMinutes } from '../src/lib/eta';
import { documentedFacts, CLAIMS, evidenceForVerification } from '../src/lib/evidence';

const here = dirname(fileURLToPath(import.meta.url));
const pack = JSON.parse(readFileSync(join(here, '..', 'public', 'packs', 'corridor-x.json'), 'utf8')) as Pack;
const exceptions = (JSON.parse(readFileSync(join(here, '..', 'public', 'exceptions.json'), 'utf8')) as { exceptions: never[] }).exceptions;
const NOW = new Date('2026-12-19T10:00:00Z');
const RED: Answers = { casualties: 'one', awake: 'yes', breathing: 'yes', signs: ['T07'] } as Answers;
const pointWithCands = (): PackPoint => pack.points.find((p) => p.cands && p.cands.length > 0) as PackPoint;

describe('Recommended badge', () => {
  it('is allowed for the primary candidate of a candidates_found result', () => {
    const r = referralOf({ pack, exceptions, answers: RED, point: pointWithCands(), now: NOW });
    expect(r?.status).toBe('candidates_found');
    expect(recommendedFor(r, r!.candidates[0].id)).toBe(true);
  });

  it('is not shown for a backup candidate', () => {
    const r = referralOf({ pack, exceptions, answers: RED, point: pointWithCands(), now: NOW });
    const backup = r!.candidates[1];
    if (backup) expect(recommendedFor(r, backup.id)).toBe(false);
  });

  it('is never shown without a referral result', () => {
    expect(recommendedFor(null, 'H001')).toBe(false);
  });

  it('no referral without a location or a colour (no fake hospital)', () => {
    expect(referralOf({ pack, exceptions, answers: {} as Answers, point: pointWithCands(), now: NOW })).toBeNull();
    expect(referralOf({ pack, exceptions, answers: RED, point: undefined, now: NOW })).toBeNull();
  });
});

describe('ETA label rules', () => {
  it('a pack-derived time is an estimate, never a red road ETA (DESIGN_SPEC section 6)', () => {
    expect(isRoadEta({ seconds: 1320, metres: 9000 })).toBe(false);
    expect(isPackEta({ seconds: 1320, metres: 9000 })).toBe(true);
    expect(etaMinutes(1320)).toBe(22);
  });
  it('only a routing-service road estimate (road: true) is red-eligible', () => {
    expect(isRoadEta({ seconds: 1320, road: true })).toBe(true);
    expect(isPackEta({ seconds: 1320, road: true })).toBe(false);
  });
  it('missing, zero or non-finite seconds read "ETA unavailable"', () => {
    expect(isRoadEta({ seconds: null })).toBe(false);
    expect(isRoadEta({ seconds: 0 })).toBe(false);
    expect(isRoadEta({ seconds: Number.NaN })).toBe(false);
  });
  it('a straight-line or mock value is never an ETA', () => {
    expect(isRoadEta({ seconds: 600, road: false })).toBe(false);
  });
});

describe('documented facts only', () => {
  const h = pack.hospitals.H001;
  it('shows designation and level, which the pack documents', () => {
    expect(documentedFacts(h)).toEqual(['fact.designated', 'fact.level']);
  });
  it('lists trauma, specialists and fastest arrival as claims that are unknown unless documented', () => {
    expect(CLAIMS.map((c) => c.key)).toEqual(['trauma', 'specialists', 'fastest']);
  });
  it('maps unverified pack hospitals to the provisional label, never documented-verified', () => {
    expect(evidenceForVerification('designated_not_verified')).toBe('provisional');
    expect(evidenceForVerification('verified_recent')).toBe('documented');
    expect(evidenceForVerification(undefined)).toBe('unknown');
  });
});
