// Referral view for the transport screens. Wraps the existing selection (lib/resultView.ts) so Way 1, Way 2 and the
// handover read the same candidates. Status follows workflow step 10-12: candidates_found or no_eligible_candidate.
import { triage, type ApiException, type Pack, type PackPoint } from 'engine';
import { buildResultView, type LegView, type ResultView } from './resultView';

export type ReferralStatus = 'candidates_found' | 'no_eligible_candidate';

export interface Referral {
  status: ReferralStatus;
  view: ResultView;
  /** Primary first, then up to two backups (step 10). */
  candidates: LegView[];
}

export function referralOf(a: { pack: Pack; exceptions: ApiException[]; answers: Parameters<typeof triage>[0]; point: PackPoint | undefined; now: Date }): Referral | null {
  const colour = triage(a.answers).colour;
  if (!colour || !a.point) return null;
  const view = buildResultView({ pack: a.pack, exceptions: a.exceptions, point: a.point, colour, now: a.now });
  if (view.none) return { status: 'no_eligible_candidate', view, candidates: [] };
  const candidates = [...view.legs, ...view.alternatives].slice(0, 3);
  return { status: 'candidates_found', view, candidates };
}

/** The Recommended badge is allowed only for the primary candidate of a candidates_found result (DESIGN_SPEC section 6). */
export function recommendedFor(r: Referral | null, hospitalId: string): boolean {
  return !!r && r.status === 'candidates_found' && r.candidates[0]?.id === hospitalId;
}
