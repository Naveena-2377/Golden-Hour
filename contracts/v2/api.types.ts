// Golden Hour 2.0 wire types. Mirror of domain.schema.json and voice.schema.json.
// Hand-written and checked field-by-field by tests/contracts_v2 (drift test).
// Revision 1, 2026-12-19, self-approved by the lead engineer; M2 review pending.
// If a field changes here, change the schema first and bump schema_version.

export type Timestamp = string; // ISO 8601 UTC, format date-time
export type Language = "ta" | "tanglish" | "en";
export type UUID = string;
export type StableId = string;
export type CapabilityCode = string;
export type ObservationCode = string;
export type DatasetVersion = string;
export type RulesVersion = string;

export interface Coordinates { lat: number; lon: number }

export interface GeoFix extends Coordinates {
  accuracy_m: number | null;
  heading_deg: number | null;
  captured_at: Timestamp;
  source: "gps" | "manual";
}

export interface LocalizedText { en: string; ta: string | null }

export interface EvidenceRecord {
  evidence_id: StableId;
  source_name: string;
  source_url: string | null;
  retrieved_at: Timestamp;
  published_at: Timestamp | null;
  verified_at: Timestamp | null;
  verification: "documented" | "human_verified" | "conflicting" | "unverified";
}

export type ObservationStatus = "reported" | "confirmed" | "unknown" | "conflicting";
export type ObservationValue = string | number | boolean | null;

export interface Observation {
  observation_id: StableId;
  code: ObservationCode;
  value: ObservationValue;
  status: ObservationStatus;
  source: "voice" | "manual" | "ems";
  observed_at: Timestamp;
}

export interface Patient {
  patient_id: StableId;
  age_group: "child" | "adult" | "older_adult" | "unknown";
  observations: Observation[]; // max 100
}

export type TransportStatus =
  | "not_contacted" | "contact_attempted" | "awaiting_ambulance" | "ambulance_en_route"
  | "ambulance_arrived" | "availability_unknown" | "alternative_advised" | "in_transit" | "arrived" | "closed";

export interface TransportState {
  status: TransportStatus;
  source: "user_reported" | "ems_confirmed" | "unknown";
  mode: "ambulance" | "alternative" | "undecided";
  destination_hospital_id: StableId | null;
  updated_at: Timestamp;
}

export interface IncidentState {
  incident_id: UUID;
  revision: number;
  created_at: Timestamp;
  updated_at: Timestamp;
  language: Language;
  incident_location: GeoFix | null;
  current_location: GeoFix | null;
  patients: Patient[]; // max 20
  patient_count: number | null;
  transport: TransportState;
}

export type CapabilityStatus = "documented" | "absent" | "unknown" | "conflicting";
export type AvailabilityStatus = "confirmed_available" | "scheduled" | "unavailable" | "unknown" | "stale";

export interface ServiceSchedule {
  timezone: "Asia/Kolkata";
  always_open: boolean;
  weekly_hours: { weekday: number; opens_at: string; closes_at: string }[];
  evidence_ids: StableId[];
}

export interface HospitalCapability {
  capability_code: CapabilityCode;
  status: CapabilityStatus;
  quantity: number | null;
  schedule: ServiceSchedule | null;
  evidence_ids: StableId[];
}

export interface AvailabilityRecord {
  capability_code: CapabilityCode;
  status: AvailabilityStatus;
  reported_at: Timestamp | null;
  expires_at: Timestamp | null;
  evidence_ids: StableId[];
}

export interface Hospital {
  hospital_id: StableId;
  name: LocalizedText;
  district: string;
  address: string | null;
  coordinates: Coordinates | null;
  entrance_coordinates: Coordinates | null;
  coordinates_verified: boolean;
  ownership: "gov" | "private" | "other";
  emergency_phone: string | null;
  phone_verified: boolean;
  capabilities: HospitalCapability[];
  availability: AvailabilityRecord[];
  designations: { scheme: string; level: number | null; evidence_ids: StableId[] }[];
  evidence_ids: StableId[];
}

export interface CareProfile {
  profile_id: StableId;
  patient_id: StableId;
  urgency: "red" | "yellow" | "green" | "unknown";
  required_capabilities: CapabilityCode[];
  preferred_capabilities: CapabilityCode[];
  rule_ids: StableId[];
  rules_version: RulesVersion;
  rule_status: "draft" | "approved";
  assessment_status: "complete" | "insufficient_information" | "professional_review_required";
}

export interface RouteEstimate {
  duration_s: number;
  distance_m: number;
  calculated_at: Timestamp;
  estimated_arrival_at: Timestamp;
  engine: "osrm" | "mock"; // "mock" is for core_v2 mocks only
  traffic_aware: false;
}

export interface ReferralCandidate {
  hospital_id: StableId;
  hospital_name: LocalizedText;
  coordinates: Coordinates;
  route: RouteEstimate | null; // null when eta_status is "unavailable"
  eta_status?: "road_estimate" | "unavailable"; // absent means road_estimate
  matched_capabilities: CapabilityCode[];
  missing_capabilities: CapabilityCode[];
  unknown_capabilities: CapabilityCode[];
  availability_status: AvailabilityStatus;
  evidence_ids: StableId[];
  reason_codes: StableId[];
  warnings: string[];
}

export type ReferralStatus =
  | "candidates_found" | "insufficient_information" | "no_eligible_candidate"
  | "routing_unavailable" | "professional_review_required";

export interface ReferralResult {
  incident_id: UUID;
  incident_revision: number;
  patient_id: StableId;
  status: ReferralStatus;
  primary: ReferralCandidate | null;
  backups: ReferralCandidate[]; // max 2
  destination_authorized: false; // always false in the prototype
  generated_at: Timestamp;
  dataset_version: DatasetVersion;
  rules_version: RulesVersion;
  demo: boolean;
  clinical_rules?: "not_approved" | "approved"; // not_approved: decision support only, primary is null
  care_requirements?: CareRequirements | null;
  eligible_count?: number;
  candidates?: ReferralCandidate[];
  exclusions?: ReferralExclusion[];
  exclusion_count?: number;
  search?: ReferralSearchSummary | null;
  review_message?: string | null;
}

export interface CareRequirements {
  codes: CapabilityCode[]; // 1 to 20, from the capability vocabulary
  requirements_source: "user_selected";
}

export interface ReferralExclusionReason {
  capability_code: CapabilityCode | null;
  reason_code: "capability_absent" | "capability_unknown" | "capability_conflicting" | "route_unavailable";
  plain_words: string;
  evidence_ids: StableId[];
}

export interface ReferralExclusion {
  hospital_id: StableId;
  hospital_name: LocalizedText;
  reasons: ReferralExclusionReason[];
}

export interface ReferralSearchSummary {
  radii_m_tried: number[];
  final_radius_m: number;
  max_radius_m: number;
  reached_max_radius: boolean;
  eligible_found: boolean;
}

export interface NavigationRequest {
  incident_id: UUID;
  origin: GeoFix;
  destination_hospital_id: StableId;
  dataset_version: DatasetVersion;
}

export interface RouteManeuver {
  instruction_code: StableId;
  road_name: string | null;
  distance_m: number;
  duration_s: number;
  location: Coordinates;
}

export interface NavigationRoute {
  route_id: StableId;
  destination_hospital_id: StableId;
  geometry: { type: "LineString"; coordinates: [number, number][] }; // [lon, lat]
  estimate: RouteEstimate;
  maneuvers: RouteManeuver[];
  generated_at: Timestamp;
  warnings: string[];
}

export interface GuidanceItem {
  guidance_id: StableId;
  language: Language;
  text: string;
  audio_url: string | null;
  evidence_ids: StableId[];
  review_status: "approved" | "draft";
  version: RulesVersion;
}

export interface HandoverReport {
  incident_id: UUID;
  generated_at: Timestamp;
  incident_location: GeoFix | null;
  patients: Patient[];
  care_profiles: CareProfile[];
  referral_results: ReferralResult[];
  transport: TransportState;
  uncertainties: string[];
  dataset_version: DatasetVersion;
  rules_version: RulesVersion;
  demo: boolean;
}

export interface DatasetManifest {
  version: DatasetVersion;
  schema_version: "2.0.0";
  generated_at: Timestamp;
  source_cutoff: Timestamp | null;
  hospital_count: number;
  district_count: number; // max 38
  synthetic: boolean;
  demo: boolean;
  assets: {
    filename: string;
    url: string;
    sha256: string;
    size_bytes: number;
    content_type: string;
  }[];
}

export interface NearbyRequest { origin: Coordinates; limit: number; dataset_version: DatasetVersion }
export interface OverlayField {
  field: string;
  value: string | null;
  evidence_status: "documented_in_source" | "unknown" | "conflicting";
  source_ids: string[];
  source_date: string | null;
  redistribution: "unresolved";
}
export interface OverlayHospital {
  hospital_id: string;
  fields: OverlayField[];
}
/** Present only when HOSPITAL_OVERLAY_PATH is configured. Null otherwise. */
export interface OverlayBlock {
  state: "configured" | "unavailable";
  hospitals: OverlayHospital[];
}
export interface NearbyResponse {
  hospitals: Hospital[];
  search_complete: boolean;
  dataset_version: DatasetVersion;
  warnings: string[];
  overlay?: OverlayBlock | null;
}
/** General hospital directory. Independent of clinical eligibility. Not a referral. */
export interface DirectoryNearbyRequest {
  origin: Coordinates;
  radius_m?: number;
  limit?: number;
  dataset_version?: DatasetVersion;
}
export interface DirectorySource {
  source_id: string;
  source_name: string;
  source_url: string | null;
  source_record_id: string | null;
  source_row_number: number | null;
  source_data_date: string | null;
  retrieved_at: string | null;
  verification: "documented" | "human_verified" | "conflicting" | "unverified";
}
/** A designation as listed in an official source. Not verified equipment and not current availability. */
export interface DesignationListing {
  designation_id: number;
  scheme: string;
  level: number | null;
  status: "listed" | "not_listed" | "unknown" | "conflicting";
  label: string;
  source_year: number | null;
  edc_date_raw: string | null;
  source_ids: string[];
  sources: DirectorySource[];
}
/** Road ETA from OSRM only. Unavailable is never replaced by a straight-line value. */
export type RoadEta =
  | { status: "available"; duration_s: number; distance_m: number; engine: "osrm"; calculated_at: Timestamp }
  | { status: "unavailable"; reason: "routing_not_configured" | "routing_unavailable" | "routing_unavailable_skipped" | "non_road_engine_rejected" };
export interface DirectoryRecord {
  hospital_id: StableId;
  name: string;
  name_ta: string | null;
  district: string | null;
  facility_type: string;
  ownership: "gov" | "private" | "other" | "unknown";
  coordinates: Coordinates;
  coordinates_verified: boolean;
  coordinate_source: string | null;
  road_eta: RoadEta;
  designations: DesignationListing[];
  /** not_documented means no documented evidence in the release. It is not absence. */
  verified_equipment: "documented" | "not_documented";
  verified_equipment_items: CapabilityCode[];
  current_availability: "not_available_in_source";
}
export interface DirectoryResponse {
  directory: DirectoryRecord[];
  directory_scope: "general_directory_independent_of_clinical_eligibility";
  origin: Coordinates;
  radius_m: number;
  within_radius_count: number;
  returned_count: number;
  ordering: "road_eta_then_straight_line_position" | "straight_line_position_only";
  road_routing: { engine: "osrm"; state: "available" | "unavailable" | "not_configured"; candidates_checked: number };
  dataset_version: DatasetVersion;
  clinically_eligible_candidates: null;
  clinically_eligible_reason: "no_capability_evidence_for_requirement";
  labels: Record<string, string>;
  warnings: string[];
}
export interface HospitalDetailsResponse {
  hospital: Hospital;
  evidence: EvidenceRecord[];
  dataset_version: DatasetVersion;
  overlay?: OverlayBlock | null;
}
export interface AssessmentRequest {
  incident_id: UUID;
  incident_revision: number;
  patient: Patient;
  language: Language;
  rules_version: RulesVersion;
}
export interface AssessmentResponse {
  incident_id: UUID;
  incident_revision: number;
  care_profile: CareProfile;
  missing_observation_codes: ObservationCode[];
  next_question_id: string | null;
  guidance_ids: StableId[];
}
export interface ReferralRequest {
  incident_id: UUID;
  incident_revision: number;
  patient: Patient;
  origin: GeoFix;
  dataset_version: DatasetVersion;
  rules_version: RulesVersion;
  care_requirements?: CareRequirements | null; // optional; omitted gives insufficient_information
}
export interface GuidanceRequest {
  guidance_ids: StableId[]; // 1 to 20
  language: Language;
  rules_version: RulesVersion;
}
export interface GuidanceResponse { items: GuidanceItem[]; warnings: string[] }

export type DependencyState = "ready" | "configured" | "unavailable" | "not_configured" | "mock";
export interface HealthResponse {
  status: "ok" | "degraded" | "unavailable";
  api_version: "2.0";
  dataset_version: DatasetVersion | null;
  services: { database: DependencyState; routing: DependencyState; voice: DependencyState; overlay?: DependencyState };
}

export type ApiErrorCode =
  | "INVALID_REQUEST" | "HOSPITAL_NOT_FOUND" | "ASSET_NOT_FOUND" | "DATASET_VERSION_MISMATCH"
  | "RULES_VERSION_MISMATCH" | "ROUTING_UNAVAILABLE" | "PROVIDER_UNAVAILABLE" | "REQUEST_TIMEOUT"
  | "RATE_LIMITED" | "INTERNAL_ERROR" | "INCIDENT_NOT_FOUND" | "STALE_REVISION"
  | "PRECONDITION_FAILED";

export interface ApiError {
  error: {
    code: ApiErrorCode;
    message: string;
    retryable: boolean;
    request_id: string;
    details?: Record<string, unknown>;
  };
}

// ---- Voice protocol (voice.schema.json) ----

export interface VoiceEvent<T, K extends string = string> {
  protocol_version: "2.0";
  type: K;
  session_id: string | null;
  turn_id: string | null;
  incident_revision: number | null;
  sequence: number;
  timestamp: Timestamp;
  payload: T;
}

export type ClientToServerType =
  | "session.start" | "context.update" | "audio.start" | "audio.commit"
  | "text.input" | "observation.confirm" | "response.cancel" | "session.end";

export type ServerToClientType =
  | "session.ready" | "transcript.partial" | "transcript.final" | "observation.proposed"
  | "observation.updated" | "assistant.text.delta" | "assistant.text.final" | "audio.output.start"
  | "audio.output.end" | "error" | "session.closed";

export type AudioFormat = "pcm_s16le";

export type VoiceFromClient =
  | VoiceEvent<{ language: Language; incident_id: UUID }, "session.start">
  | VoiceEvent<{ incident: IncidentState }, "context.update">
  | VoiceEvent<{ format: AudioFormat; sample_rate_hz: 16000; channels: 1 }, "audio.start">
  | VoiceEvent<Record<string, never>, "audio.commit">
  | VoiceEvent<{ text: string }, "text.input">
  | VoiceEvent<{ patient_id: StableId; observations: Observation[] }, "observation.confirm">
  | VoiceEvent<{ response_id: StableId }, "response.cancel">
  | VoiceEvent<Record<string, never>, "session.end">;

export type VoiceFromServer =
  | VoiceEvent<{ supported_input_formats: AudioFormat[]; supported_output_formats: AudioFormat[] }, "session.ready">
  | VoiceEvent<{ text: string }, "transcript.partial">
  | VoiceEvent<{ text: string }, "transcript.final">
  | VoiceEvent<{ patient_id: StableId; observations: Observation[] }, "observation.proposed">
  | VoiceEvent<{ incident: IncidentState }, "observation.updated">
  | VoiceEvent<{ response_id: StableId; text: string }, "assistant.text.delta">
  | VoiceEvent<{ response_id: StableId; text: string }, "assistant.text.final">
  | VoiceEvent<{ response_id: StableId; format: AudioFormat; sample_rate_hz: number; channels: 1 }, "audio.output.start">
  | VoiceEvent<{ response_id: StableId }, "audio.output.end">
  | VoiceEvent<{ error: ApiError["error"]; recoverable: boolean }, "error">
  | VoiceEvent<{ reason: "client_ended" | "idle_timeout" | "session_timeout" | "cancelled" | "error" | "server_shutdown" }, "session.closed">;
