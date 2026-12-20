// Golden Hour 2.0 incident workflow (docs/v2/06_WORKFLOWS.md). Pure reducer: no React, no GPS, no engine calls.
// The assessment itself (questions, triage, selection) stays in state.ts; this reducer owns the steps around it:
// entry, contact, transport choice (Way 1 ambulance / Way 2 live navigation), handover and close.
// Safety rules enforced here:
//  - Way 2 navigation starts only after EMS advice is recorded AND the destination is confirmed (step 20).
//  - The record is never deleted: closing keeps the event log (step 28).
//  - The event log holds event names only, never coordinates (NFR-08).
import type { Lang } from '../i18n';

export type Tab = 'home' | 'map' | 'report' | 'profile';
export type Stage = 'landing' | 'details' | 'assess' | 'way1' | 'way2' | 'nav' | 'handover' | 'closing' | 'closed';
export type ContactStatus = 'with_patient' | 'reporting_for_other' | 'not_with_patient';
export type AmbulanceStatus = 'requested' | 'on_the_way' | 'arrived' | 'not_known';
export type AdvisorRole = 'ems_control' | 'professional' | 'other';
export type HandoverView = 'ambulance' | 'driver' | 'clinician';
export type Way = 'way1' | 'way2';

/** The likely path without asking the bystander: "self" (no ambulance) goes to way2, anything else to way1. */
export function likelyWay(transportHint: string | null): Way {
  return transportHint === 'self' ? 'way2' : 'way1';
}

export interface Incident { id: string; createdAt: number; datasetVersion: string; rulesVersion: string }
export interface Advice { advisor: AdvisorRole; at: number }
/** A destination changed after one was chosen. Only a recorded EMS or professional instruction does this (step 18). */
export interface DestinationOverride { hospitalId: string; advisor: AdvisorRole; at: number }

export interface WorkflowState {
  tab: Tab;
  stage: Stage;
  incident: Incident | null;
  contact: ContactStatus;
  lang: Lang;
  way: Way | null;
  /** User-reported ambulance status. Never labelled EMS-confirmed in this build (step 14). */
  ambulance: { status: AmbulanceStatus; source: 'user_reported'; at: number } | null;
  /** Hospital chosen for the transport path (primary or a backup). */
  destinationId: string | null;
  destinationConfirmed: boolean;
  advice: Advice | null;
  handoverView: HandoverView;
  closeReason: string | null;
  /** Current revision per observation key (answers). A correction is a new revision; stale revisions are rejected (step 8). */
  revisions: Record<string, number>;
  /** Destination instructions given after a destination was chosen (step 18). Never written by the engine. */
  overrides: DestinationOverride[];
  /** Entrance or gate at the destination, typed by the reporter. Empty means not recorded. Free text, never logged. */
  entrance: string;
  /** Event names only. No coordinates, no names (NFR-08). */
  record: string[];
}

export const ENTRANCE_MAX = 80;

export type WorkflowAction =
  | { type: 'TAB'; tab: Tab }
  | { type: 'START'; incident: Incident }
  | { type: 'SET_CONTACT'; contact: ContactStatus }
  | { type: 'SET_LANG'; lang: Lang }
  | { type: 'CONTINUE_DETAILS' }
  | { type: 'BACK_TO_LANDING' }
  | { type: 'BACK_TO_DETAILS' }
  | { type: 'CHOOSE_WAY'; way: Way }
  | { type: 'SWITCH_WAY' }
  | { type: 'SELECT_DESTINATION'; hospitalId: string }
  | { type: 'SET_AMBULANCE'; status: AmbulanceStatus; at: number }
  | { type: 'RECORD_ADVICE'; advisor: AdvisorRole; at: number }
  | { type: 'CONFIRM_DESTINATION' }
  | { type: 'START_NAV' }
  | { type: 'STOP_NAV' }
  | { type: 'OPEN_HANDOVER' }
  | { type: 'SET_HANDOVER_VIEW'; view: HandoverView }
  | { type: 'BACK' }
  | { type: 'OPEN_CLOSE' }
  | { type: 'CLOSE_INCIDENT'; reason: string }
  | { type: 'OBS_SET'; key: string; baseRevision: number }
  | { type: 'OVERRIDE_DESTINATION'; hospitalId: string; advisor: AdvisorRole; at: number }
  | { type: 'SET_ENTRANCE'; text: string }
  | { type: 'RESET' };

export function initialWorkflow(lang: Lang): WorkflowState {
  return {
    tab: 'home', stage: 'landing', incident: null, contact: 'with_patient', lang, way: null, ambulance: null,
    destinationId: null, destinationConfirmed: false, advice: null, handoverView: 'ambulance', closeReason: null,
    revisions: {}, overrides: [], entrance: '', record: [],
  };
}

export type NavBlock = 'advice' | 'destination';

/** Way 2 precondition (step 20). Returns the first missing step, or null when navigation may start. */
export function navigationBlock(s: Pick<WorkflowState, 'advice' | 'destinationId' | 'destinationConfirmed' | 'way'>): NavBlock | null {
  // No-ambulance path (way2): the bystander takes the patient to a hospital they can pick. No EMS advice is needed.
  if (s.way === 'way2') return s.destinationId ? null : 'destination';
  if (!s.advice) return 'advice';
  if (!s.destinationId || !s.destinationConfirmed) return 'destination';
  return null;
}

const log = (s: WorkflowState, event: string): string[] => [...s.record, event];

export function workflowReducer(s: WorkflowState, a: WorkflowAction): WorkflowState {
  switch (a.type) {
    case 'TAB':
      return { ...s, tab: a.tab };
    case 'OBS_SET': {
      // The caller names the revision its change is based on. A mismatch means the view was stale: rejected unchanged.
      const cur = s.revisions[a.key] ?? 0;
      if (cur !== a.baseRevision) return s;
      return { ...s, revisions: { ...s.revisions, [a.key]: cur + 1 }, record: log(s, `observation_revision:${a.key}:${cur + 1}`) };
    }
    case 'OVERRIDE_DESTINATION':
      // Only in Way 1, and only to change a destination that was already chosen. The engine never does this.
      if (s.stage !== 'way1' || s.destinationId === null || s.destinationId === a.hospitalId) return s;
      return {
        ...s, destinationId: a.hospitalId, destinationConfirmed: false,
        overrides: [...s.overrides, { hospitalId: a.hospitalId, advisor: a.advisor, at: a.at }],
        record: log(s, `destination_overridden:${a.advisor}`),
      };
    case 'START':
      if (s.stage !== 'landing') return s;
      return { ...s, tab: 'home', stage: 'details', incident: a.incident, record: log(s, 'incident_started') };
    case 'SET_CONTACT':
      return { ...s, contact: a.contact, record: log(s, `contact:${a.contact}`) };
    case 'SET_LANG':
      return { ...s, lang: a.lang };
    case 'CONTINUE_DETAILS':
      return s.stage === 'details' ? { ...s, stage: 'assess' } : s;
    case 'BACK_TO_LANDING':
      return s.stage === 'details' ? { ...s, stage: 'landing', incident: null, record: log(s, 'start_cancelled') } : s;
    case 'BACK_TO_DETAILS':
      return s.stage === 'assess' ? { ...s, stage: 'details' } : s;
    case 'CHOOSE_WAY':
      if (s.stage !== 'assess') return s;
      return { ...s, way: a.way, stage: a.way === 'way1' ? 'way1' : 'way2', record: log(s, `way_chosen:${a.way}`) };
    case 'SWITCH_WAY': {
      // Both final outputs stay one tap away: ambulance (way1) and no ambulance (way2).
      if (s.stage !== 'way1' && s.stage !== 'way2') return s;
      const way: Way = s.stage === 'way1' ? 'way2' : 'way1';
      return { ...s, way, stage: way, record: log(s, `way_switched:${way}`) };
    }
    case 'SELECT_DESTINATION':
      return { ...s, destinationId: a.hospitalId, destinationConfirmed: false };
    case 'SET_ENTRANCE':
      // Free text stays in state only; the event log never receives it.
      return { ...s, entrance: a.text.slice(0, ENTRANCE_MAX) };
    case 'SET_AMBULANCE':
      return { ...s, ambulance: { status: a.status, source: 'user_reported', at: a.at }, record: log(s, `ambulance:${a.status}`) };
    case 'RECORD_ADVICE':
      return { ...s, advice: { advisor: a.advisor, at: a.at }, record: log(s, `advice_recorded:${a.advisor}`) };
    case 'CONFIRM_DESTINATION':
      if (!s.destinationId) return s;
      return { ...s, destinationConfirmed: true, record: log(s, `destination_confirmed:${s.destinationId}`) };
    case 'START_NAV':
      if (s.stage !== 'way2' || navigationBlock(s) !== null) return s;
      return { ...s, stage: 'nav', record: log(s, 'navigation_started') };
    case 'STOP_NAV':
      return s.stage === 'nav' ? { ...s, stage: 'way2', record: log(s, 'navigation_stopped') } : s;
    case 'OPEN_HANDOVER':
      if (s.stage !== 'way1' && s.stage !== 'nav' && s.stage !== 'way2') return s;
      return { ...s, stage: 'handover', record: log(s, 'handover_viewed') };
    case 'SET_HANDOVER_VIEW':
      return { ...s, handoverView: a.view };
    case 'BACK':
      switch (s.stage) {
        case 'way1': case 'way2': return { ...s, stage: 'assess' };
        case 'nav': return { ...s, stage: 'way2' };
        case 'handover': return { ...s, stage: s.way === 'way2' ? 'way2' : 'way1' };
        case 'closing': return { ...s, stage: 'handover' };
        default: return s;
      }
    case 'OPEN_CLOSE':
      return s.stage === 'handover' ? { ...s, stage: 'closing' } : s;
    case 'CLOSE_INCIDENT':
      if (s.stage !== 'closing' || !a.reason.trim()) return s;
      return { ...s, stage: 'closed', closeReason: a.reason, record: log(s, `incident_closed:${a.reason}`) };
    case 'RESET':
      return { ...initialWorkflow(s.lang), tab: 'home' };
  }
}
