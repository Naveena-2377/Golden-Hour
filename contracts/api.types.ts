// ---- enums ----
export type Colour = 'red' | 'yellow' | 'green';
export type Period = 'day' | 'night';
export type Dir = 'F' | 'R';
export type Capability = 'emergency' | 'surgery' | 'ct' | 'blood';
export type Ownership = 'gov' | 'private';
export type Verification = 'designated_not_verified' | 'verified_recent' | 'stale';
export type SelectReason =
  | 'L1_NEAREST' | 'NO_L1_FOUND' | 'PREFERRED' | 'NONE';

// ---- data pack ----
export interface LocalizedText { en: string; ta: string }

export interface PackHospital {
  name: LocalizedText;
  lat: number; lon: number;
  level: 1 | 2 | 3;
  ownership: Ownership;
  phone: string | null;            // only verified numbers
  is_emergency: boolean;
  verification: Verification;
  source: string;
  source_date: string;             // YYYY-MM-DD
}

export type Cand = [hospitalId: string, baseSeconds: number, metres: number];

export interface PackPoint {
  id: string;                      // 'P0420F'
  km: number; dir: Dir;
  lat: number; lon: number;
  cands: Cand[];
}

export interface Rules {
  version: string;
  status: 'draft' | 'approved';
  approved_by: string | null;
  approved_on: string | null;
  thresholds: { red_l1_max_km: number; off_corridor_m: number; gps_max_error_m: number; stale_data_days: number };
  triage: { tiles: string[] };
  destination: {
    red:    { definitive_level: 1; stabilise_levels: (2 | 3)[] };
    yellow: { prefer: { ownership: Ownership; levels: (1 | 2 | 3)[] } };
    green:  { prefer: { ownership: Ownership; levels: (1 | 2 | 3)[] } };
  };
  required_capabilities: Record<Colour, Capability[]>;
}

export interface Pack {
  pack_id: string; version: string; demo: boolean; synthetic?: boolean;
  built_at: string; osm_date: string; rules_version: string;
  corridor: { id: string; name: string; highway: string; km_min: number; km_max: number;
              dir_labels: Record<Dir, LocalizedText> };
  rules: Rules;
  speed: { day: number; night: number; night_from: string; night_to: string };
  hospitals: Record<string, PackHospital>;
  points: PackPoint[];
  h2h: Record<string, Record<string, [seconds: number, metres: number]>>;
}

export interface Manifest {
  pack_id: string; version: string; sha256: string; size_bytes: number;
  built_at: string; demo: boolean; rules_version: string; pack_url: string;
}

export interface ApiException {
  id: number; hospital_id: string; capability: Capability;
  from_ts: string; until_ts: string; note?: string | null;
}
export interface ExceptionsFile { corridor: string; generated_at: string; exceptions: ApiException[] }

// ---- engine ----
export interface Answers {
  casualties?: 'one' | 'two' | 'three_plus' | 'unsure';
  awake?: 'yes' | 'no' | 'unsure';
  breathing?: 'yes' | 'no' | 'unsure';
  signs?: string[];                // tile ids T01..T11; [] means "None of these"
  canWalk?: 'yes' | 'no' | 'unsure';
}
export interface TriageResult { colour?: Colour; next?: 'Q1' | 'Q2' | 'Q3' | 'Q4' | 'Q5'; reasons: string[] }

export interface SelectInput {
  colour: Colour; point: PackPoint; pack: Pick<Pack, 'hospitals' | 'rules' | 'speed' | 'h2h'>;
  exceptions: ApiException[]; now: string; period: Period;
}
export interface PlanLeg { hospital_id: string; seconds: number; metres: number; from: string | null }
export interface SkippedHospital { hospital_id: string; capability: Capability; until_ts: string }
/** A stabilisation hospital reached sooner than the Level 1 plan. Never selected automatically. */
export interface StabiliseOption {
  hospital_id: string; seconds: number; metres: number; from: null;
  status: 'requires_protocol';
  /** Validated hospital-to-hospital leg to the Level 1 plan hospital (h2h). */
  transfer: PlanLeg;
}
export interface SelectResult {
  plan: PlanLeg[]; alternatives: string[]; reason: SelectReason; skipped: SkippedHospital[];
  stabilise_option: StabiliseOption | null;
}
export interface SnapResult {
  status: 'fixed' | 'off_coverage' | 'need_manual';
  point?: PackPoint; distance_m?: number; ambiguous_direction?: boolean;
}

// ---- events and alerts ----
export type EventType =
  | 'session_start' | 'lang_change' | 'location_fixed' | 'location_manual' | 'off_coverage'
  | 'gps_denied' | 'answer' | 'result' | 'tap_call_108' | 'tap_call_112' | 'tap_navigate'
  | 'tap_call_hospital' | 'handover_view' | 'override_108' | 'decision_ms';
export interface CaseEvent { seq: number; ts: string; type: EventType; payload: Record<string, unknown> }
export interface EventsRequest { case_id: string; pack_version: string; rules_version: string; events: CaseEvent[] }
export interface MockAlertRequest {
  case_id: string; hospital_id: string; colour: Colour; signs: string[];
  casualties: Answers['casualties']; eta_min: number; plan: string[];
}
export interface MockAlertResponse { alert_id: number; status: 'MOCK_NOT_SENT'; created_at: string }

// ---- dashboard ----
export interface GapSummary {
  corridor: string; category: Colour; period: Period; total_km: number; km_with_gap: number;
  median_gap_min: number; worst_gap_min: number; km_over_10: number; km_over_20: number; km_over_30: number;
}
export interface GapProperties {
  point_id: string; km: number; dir: Dir; category: Colour; period: Period;
  gap_min: number | null; emergency_id: string; emergency_min: number;
  suitable_id: string | null; suitable_min: number | null; black_spot: string | null;
}
export interface GapFeature {
  type: 'Feature'; geometry: { type: 'LineString'; coordinates: [number, number][] }; properties: GapProperties;
}
export interface GapCollection {
  type: 'FeatureCollection'; summary: GapSummary;
  meta: { run_id: string; pack_version: string; rules_version: string; osm_date: string;
          synthetic: boolean; assumptions: { speed_day: number; speed_night: number; stabilise_min: number[] } };
  features: GapFeature[];
}
export interface Stretch { dir: Dir; km_from: number; km_to: number; length_km: number; max_gap_min: number; mean_gap_min: number }
export interface WhatIfChange { hospital_id: string; set_level?: 1 | 2 | 3; restore_capability?: Capability }
export interface WhatIfRequest {
  corridor: string; category: Colour; period: Period; stabilise_min?: 30 | 120;
  changes: WhatIfChange[]; include_geojson?: boolean;
}
export interface WhatIfResponse {
  base: GapSummary; scenario: GapSummary;
  delta: { km_improved: number; median_gap_delta_min: number; worst_gap_delta_min: number; total_minutes_saved: number };
  geojson: GapCollection | null;
}

// ---- admin ----
export interface HospitalInput {
  name_en: string; name_ta?: string; lat: number; lon: number; address?: string;
  ownership: Ownership; phone?: string; phone_verified?: boolean; is_emergency?: boolean;
  designations: { scheme: 'TAEI' | 'NK48'; level: 1 | 2 | 3; order_ref?: string; effective_on?: string }[];
  source: { name: string; url?: string; retrieved_on: string };
  coords_checked?: boolean; checked_by?: string;
}
export interface Paged<T> { items: T[]; total: number }
export interface ApiError { error: { code: string; message: string; details?: Record<string, unknown> } }
