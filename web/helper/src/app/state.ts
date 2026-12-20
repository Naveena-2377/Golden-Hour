// OWNER: M4. M4-02 client state machine (docs/02_ARCHITECTURE.md 9.5). Pure reducer: no side effects, no engine logic of our own.
import { triage, type Answers, type PackPoint } from 'engine';
import type { Lang } from '../i18n';

export type Screen = 'HOME' | 'ASKING' | 'RESULT' | 'HANDOVER' | 'KM_ENTRY' | 'OFF_COVERAGE';
export type LocStatus = 'IDLE' | 'LOCATING' | 'FIXED' | 'MANUAL' | 'OFF_COVERAGE' | 'DENIED' | 'INACCURATE' | 'UNAVAILABLE';

export interface Location {
  status: LocStatus;
  point?: PackPoint;
  /** Both directions at this spot when we could not tell them apart (UI asks "which side?"). */
  ambiguousWith?: PackPoint;
  /** Device-only. Shown to read to 108; NEVER logged or sent (NFR-08). */
  coords?: { lat: number; lon: number };
  accuracy_m?: number;
  startedAt?: number;
}
export interface State { screen: Screen; returnTo: Screen; lang: Lang; answers: Answers; loc: Location; caseId: string }

export type Action =
  | { type: 'START'; now: number }
  | { type: 'ANSWER'; key: keyof Answers; value: Answers[keyof Answers] }
  | { type: 'BACK' }
  | { type: 'SET_LANG'; lang: Lang }
  | { type: 'GOTO'; screen: Screen }
  | { type: 'LOC_FIXED'; point: PackPoint; coords: { lat: number; lon: number }; accuracy_m: number; ambiguousWith?: PackPoint }
  | { type: 'LOC_MANUAL'; point: PackPoint }
  | { type: 'GPS_RETRY'; now: number }
  | { type: 'LOC_STATUS'; status: 'OFF_COVERAGE' | 'DENIED' | 'INACCURATE' | 'UNAVAILABLE'; coords?: { lat: number; lon: number }; accuracy_m?: number }
  | { type: 'CHOOSE_POINT'; point: PackPoint }
  | { type: 'RESET'; caseId: string };

/** Answer order = question order. Used by BACK (clears the latest answer and everything after it). */
export const ANSWER_ORDER: (keyof Answers)[] = ['casualties', 'awake', 'breathing', 'signs', 'canWalk'];

export function initState(lang: Lang, caseId: string): State {
  return { screen: 'HOME', returnTo: 'HOME', lang, answers: {}, loc: { status: 'IDLE' }, caseId };
}

function dropLastAnswer(a: Answers): Answers {
  const out = { ...a };
  for (let i = ANSWER_ORDER.length - 1; i >= 0; i--) {
    if (out[ANSWER_ORDER[i]] !== undefined) { delete out[ANSWER_ORDER[i]]; break; }
  }
  return out;
}
const hasAnswers = (a: Answers) => ANSWER_ORDER.some((k) => a[k] !== undefined);
const screenFor = (a: Answers): Screen => (triage(a).colour ? 'RESULT' : 'ASKING');

export function reducer(s: State, a: Action): State {
  switch (a.type) {
    case 'START':
      return { ...s, screen: 'ASKING', answers: {}, loc: { status: 'LOCATING', startedAt: a.now } };
    case 'ANSWER': {
      const answers = { ...s.answers, [a.key]: a.value } as Answers;
      return { ...s, answers, screen: screenFor(answers) };       // stops asking as soon as the result is Red (FR-09)
    }
    case 'BACK': {
      switch (s.screen) {
        case 'ASKING': case 'RESULT': case 'OFF_COVERAGE': {
          if (s.screen === 'ASKING' && !hasAnswers(s.answers)) return { ...s, screen: 'HOME' };
          const answers = dropLastAnswer(s.answers);            // back clears later answers
          return { ...s, answers, screen: 'ASKING' };
        }
        case 'HANDOVER': return { ...s, screen: 'RESULT' };
        case 'KM_ENTRY':
          // Opened automatically from RESULT (GPS denied/inaccurate): going back must not bounce straight into KM_ENTRY again.
          return s.returnTo === 'RESULT' ? { ...s, answers: dropLastAnswer(s.answers), screen: 'ASKING' } : { ...s, screen: s.returnTo };
        default: return s;
      }
    }
    case 'SET_LANG': return { ...s, lang: a.lang };               // answers untouched (FR-19)
    case 'GOTO': return { ...s, screen: a.screen, returnTo: s.screen === 'KM_ENTRY' ? s.returnTo : s.screen };
    case 'LOC_FIXED':
      return { ...s, loc: { status: 'FIXED', point: a.point, ambiguousWith: a.ambiguousWith, coords: a.coords, accuracy_m: a.accuracy_m, startedAt: s.loc.startedAt } };
    case 'LOC_MANUAL':
      return { ...s, screen: triage(s.answers).colour ? 'RESULT' : 'ASKING', loc: { status: 'MANUAL', point: a.point } };
    case 'LOC_STATUS':
      // A manual or fixed location is never overwritten by a late GPS error.
      if (s.loc.status === 'MANUAL' || s.loc.status === 'FIXED') return s;
      return { ...s, loc: { ...s.loc, status: a.status, coords: a.coords ?? s.loc.coords, accuracy_m: a.accuracy_m ?? s.loc.accuracy_m } };
    case 'GPS_RETRY':
      // Person asked for GPS again: a manual or denied location is replaced by a new watch (the watch decides the fix).
      return { ...s, loc: { status: 'LOCATING', startedAt: a.now } };
    case 'CHOOSE_POINT': return { ...s, loc: { ...s.loc, point: a.point, ambiguousWith: undefined } };
    case 'RESET': return initState(s.lang, a.caseId);
  }
}
