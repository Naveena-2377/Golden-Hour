"""Pydantic 2 models for the Golden Hour 2.0 REST bodies. Owner: M2.

Mirrors contracts/v2/domain.schema.json. Bounds, enums and required fields come from the schema.
Every model forbids extra properties, as the schema does (additionalProperties: false). In particular
referralRequest rejects client-supplied care requirements.
"""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal, get_args

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

# ---- patterns copied from domain.schema.json $defs --------------------------------------------
STABLE_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$"
CODE_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"
VERSION_PATTERN = r"^[a-z0-9][a-z0-9._-]{0,63}$"
UUID_PATTERN = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
HHMM_PATTERN = r"^([01][0-9]|2[0-3]):[0-5][0-9]$"
SHA256_PATTERN = r"^[a-f0-9]{64}$"
FILENAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"

# ---- prototype limits (README decisions 3) ----------------------------------------------------
MAX_PATIENTS = 20
MAX_OBSERVATIONS = 100
MAX_TEXT = 2000
MAX_BACKUPS = 2
MAX_NEARBY = 50

StableId = Annotated[str, Field(pattern=STABLE_ID_PATTERN)]
CapabilityCode = Annotated[str, Field(pattern=CODE_PATTERN)]
ObservationCode = Annotated[str, Field(pattern=CODE_PATTERN)]
DatasetVersion = Annotated[str, Field(pattern=VERSION_PATTERN)]
RulesVersion = Annotated[str, Field(pattern=VERSION_PATTERN)]
UUIDString = Annotated[str, Field(pattern=UUID_PATTERN)]
Latitude = Annotated[float, Field(ge=-90, le=90)]
Longitude = Annotated[float, Field(ge=-180, le=180)]
Language = Literal["ta", "tanglish", "en"]


def _require_timezone(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include a timezone offset")
    return value


def _unique(values: list[Any]) -> list[Any]:
    if len(set(values)) != len(values):
        raise ValueError("items must be unique")
    return values


Timestamp = Annotated[datetime, AfterValidator(_require_timezone)]


class WireModel(BaseModel):
    """Base for every wire object. Unknown properties are rejected."""

    model_config = ConfigDict(extra="forbid")


# ---- shared value objects ---------------------------------------------------------------------
class Coordinates(WireModel):
    lat: Latitude
    lon: Longitude


class GeoFix(WireModel):
    lat: Latitude
    lon: Longitude
    accuracy_m: Annotated[float | None, Field(ge=0)] = None
    heading_deg: Annotated[float | None, Field(ge=0, le=360)] = None
    captured_at: Timestamp
    source: Literal["gps", "manual"]


class LocalizedText(WireModel):
    en: Annotated[str, Field(min_length=1)]
    ta: str | None = None


class Observation(WireModel):
    observation_id: StableId
    code: ObservationCode
    value: Annotated[str, Field(min_length=1, max_length=MAX_TEXT)] | int | float | bool | None
    status: Literal["reported", "confirmed", "unknown", "conflicting"]
    source: Literal["voice", "manual", "ems"]
    observed_at: Timestamp


class Patient(WireModel):
    patient_id: StableId
    age_group: Literal["child", "adult", "older_adult", "unknown"]
    observations: Annotated[list[Observation], Field(max_length=MAX_OBSERVATIONS)]


class EvidenceRecord(WireModel):
    evidence_id: StableId
    source_name: Annotated[str, Field(min_length=1)]
    source_url: str | None
    retrieved_at: Timestamp
    published_at: Timestamp | None
    verified_at: Timestamp | None
    verification: Literal["documented", "human_verified", "conflicting", "unverified"]


# ---- hospital directory -----------------------------------------------------------------------
class WeeklyHours(WireModel):
    weekday: Annotated[int, Field(ge=1, le=7)]
    opens_at: Annotated[str, Field(pattern=HHMM_PATTERN)]
    closes_at: Annotated[str, Field(pattern=HHMM_PATTERN)]


class ServiceSchedule(WireModel):
    timezone: Literal["Asia/Kolkata"]
    always_open: bool
    weekly_hours: Annotated[list[WeeklyHours], Field(max_length=14)]
    evidence_ids: Annotated[list[StableId], AfterValidator(_unique)]


class HospitalCapability(WireModel):
    capability_code: CapabilityCode
    status: Literal["documented", "absent", "unknown", "conflicting"]
    quantity: Annotated[int | None, Field(ge=0)] = None
    schedule: ServiceSchedule | None
    evidence_ids: Annotated[list[StableId], AfterValidator(_unique)]


class AvailabilityRecord(WireModel):
    capability_code: CapabilityCode
    status: Literal["confirmed_available", "scheduled", "unavailable", "unknown", "stale"]
    reported_at: Timestamp | None
    expires_at: Timestamp | None
    evidence_ids: Annotated[list[StableId], AfterValidator(_unique)]


class Designation(WireModel):
    scheme: Annotated[str, Field(min_length=1)]
    level: Annotated[int | None, Field(ge=1)]
    evidence_ids: Annotated[list[StableId], AfterValidator(_unique)]


class Hospital(WireModel):
    hospital_id: StableId
    name: LocalizedText
    district: Annotated[str, Field(min_length=1)]
    address: str | None
    coordinates: Coordinates | None
    entrance_coordinates: Coordinates | None
    coordinates_verified: bool
    ownership: Literal["gov", "private", "other"]
    emergency_phone: str | None
    phone_verified: bool
    capabilities: list[HospitalCapability]
    availability: list[AvailabilityRecord]
    designations: list[Designation]
    evidence_ids: Annotated[list[StableId], AfterValidator(_unique)]


# ---- routing ----------------------------------------------------------------------------------
class RouteEstimate(WireModel):
    duration_s: Annotated[float, Field(ge=0)]
    distance_m: Annotated[float, Field(ge=0)]
    calculated_at: Timestamp
    estimated_arrival_at: Timestamp
    engine: Literal["osrm", "mock"]
    # Prototype: no live-traffic claim. Schema const false.
    traffic_aware: Literal[False]


class RouteManeuver(WireModel):
    instruction_code: StableId
    road_name: str | None
    distance_m: Annotated[float, Field(ge=0)]
    duration_s: Annotated[float, Field(ge=0)]
    location: Coordinates


class RouteGeometry(WireModel):
    type: Literal["LineString"]
    # GeoJSON [lon, lat] pairs.
    coordinates: Annotated[list[Annotated[list[float], Field(min_length=2, max_length=2)]], Field(min_length=2)]


# ---- assessment and referral ------------------------------------------------------------------
class CareProfile(WireModel):
    profile_id: StableId
    patient_id: StableId
    urgency: Literal["red", "yellow", "green", "unknown"]
    required_capabilities: Annotated[list[CapabilityCode], AfterValidator(_unique)]
    preferred_capabilities: Annotated[list[CapabilityCode], AfterValidator(_unique)]
    rule_ids: Annotated[list[StableId], AfterValidator(_unique)]
    rules_version: RulesVersion
    rule_status: Literal["draft", "approved"]
    assessment_status: Literal["complete", "insufficient_information", "professional_review_required"]


def _omit_none_keys(keys: tuple[str, ...]):
    """Wrap serializer: optional additive referral keys are left out of the output when they are None."""

    def serialize(self, handler: SerializerFunctionWrapHandler) -> dict:
        data = handler(self)
        for key in keys:
            if data.get(key) is None:
                data.pop(key, None)
        return data

    return model_serializer(mode="wrap")(serialize)


class ReferralCandidate(WireModel):
    hospital_id: StableId
    hospital_name: LocalizedText
    coordinates: Coordinates
    # route is null when no road ETA exists (eta_status "unavailable"). A straight-line distance is never an ETA.
    route: RouteEstimate | None
    eta_status: Literal["road_estimate", "unavailable"] | None = None  # None is omitted on output; the engine always sets it
    matched_capabilities: Annotated[list[CapabilityCode], AfterValidator(_unique)]
    missing_capabilities: Annotated[list[CapabilityCode], AfterValidator(_unique)]
    unknown_capabilities: Annotated[list[CapabilityCode], AfterValidator(_unique)]
    availability_status: Literal["confirmed_available", "scheduled", "unavailable", "unknown", "stale"]
    evidence_ids: Annotated[list[StableId], AfterValidator(_unique)]
    reason_codes: Annotated[list[StableId], AfterValidator(_unique)]
    warnings: list[str]

    _serialize = _omit_none_keys(("eta_status",))


class AssessmentRequest(WireModel):
    incident_id: UUIDString
    incident_revision: Annotated[int, Field(ge=0)]
    patient: Patient
    language: Language
    rules_version: RulesVersion


class AssessmentResponse(WireModel):
    incident_id: UUIDString
    incident_revision: Annotated[int, Field(ge=0)]
    care_profile: CareProfile
    missing_observation_codes: Annotated[list[ObservationCode], AfterValidator(_unique)]
    next_question_id: str | None
    guidance_ids: Annotated[list[StableId], AfterValidator(_unique)]


class CareRequirements(WireModel):
    """Care requirements chosen explicitly by the caller from the capability vocabulary (config/v2).

    The server never infers requirements from observations or from a language model. Omitting this
    object gives insufficient_information, not a guessed profile.
    """

    codes: Annotated[list[CapabilityCode], Field(min_length=1, max_length=20), AfterValidator(_unique)]
    requirements_source: Literal["user_selected"]


class ReferralExclusionReason(WireModel):
    capability_code: CapabilityCode | None
    reason_code: Literal["capability_absent", "capability_unknown", "capability_conflicting", "route_unavailable"]
    plain_words: Annotated[str, Field(min_length=1, max_length=300)]
    evidence_ids: Annotated[list[StableId], AfterValidator(_unique)]


class ReferralExclusion(WireModel):
    hospital_id: StableId
    hospital_name: LocalizedText
    reasons: Annotated[list[ReferralExclusionReason], Field(min_length=1)]


class ReferralSearchSummary(WireModel):
    radii_m_tried: Annotated[list[float], Field(min_length=1)]
    final_radius_m: Annotated[float, Field(ge=0)]
    max_radius_m: Annotated[float, Field(ge=0)]
    reached_max_radius: bool
    eligible_found: bool


class ReferralRequest(WireModel):
    """Client sends the patient, origin and optional explicit care requirements.

    Client-side required_capabilities and preferred_capabilities are rejected. Requirements come only
    from care_requirements, chosen by the caller, and are never inferred from observations.
    """

    incident_id: UUIDString
    incident_revision: Annotated[int, Field(ge=0)]
    patient: Patient
    origin: GeoFix
    dataset_version: DatasetVersion
    rules_version: RulesVersion
    care_requirements: CareRequirements | None = None


class ReferralResult(WireModel):
    incident_id: UUIDString
    incident_revision: Annotated[int, Field(ge=0)]
    patient_id: StableId
    status: Literal["candidates_found", "insufficient_information", "no_eligible_candidate",
                    "routing_unavailable", "professional_review_required"]
    primary: ReferralCandidate | None
    backups: Annotated[list[ReferralCandidate], Field(max_length=MAX_BACKUPS)]
    # The engine never authorises transport. Schema const false.
    destination_authorized: Literal[False]
    generated_at: Timestamp
    dataset_version: DatasetVersion
    rules_version: RulesVersion
    demo: bool
    # Additive fields (contract change request, see contracts/v2/domain.schema.json). Defaults keep
    # the mock service and older fixtures valid.
    # None means not provided (mock output and older fixtures). The real engine always sets every key.
    clinical_rules: Literal["not_approved", "approved"] | None = None
    care_requirements: CareRequirements | None = None
    eligible_count: Annotated[int, Field(ge=0)] | None = None
    # Ranked eligible candidates. Filled when clinical_rules is not_approved (decision support only).
    candidates: list[ReferralCandidate] | None = None
    exclusions: list[ReferralExclusion] | None = None
    exclusion_count: Annotated[int, Field(ge=0)] | None = None
    search: ReferralSearchSummary | None = None
    review_message: Annotated[str, Field(max_length=300)] | None = None

    _serialize = _omit_none_keys(("clinical_rules", "care_requirements", "eligible_count", "candidates",
                                  "exclusions", "exclusion_count", "search", "review_message"))


class NavigationRequest(WireModel):
    incident_id: UUIDString
    origin: GeoFix
    destination_hospital_id: StableId
    dataset_version: DatasetVersion


class NavigationRoute(WireModel):
    route_id: StableId
    destination_hospital_id: StableId
    geometry: RouteGeometry
    estimate: RouteEstimate
    maneuvers: list[RouteManeuver]
    generated_at: Timestamp
    warnings: list[str]


# ---- guidance ---------------------------------------------------------------------------------
class GuidanceRequest(WireModel):
    guidance_ids: Annotated[list[StableId], Field(min_length=1, max_length=20), AfterValidator(_unique)]
    language: Language
    rules_version: RulesVersion


class GuidanceItem(WireModel):
    guidance_id: StableId
    language: Language
    text: Annotated[str, Field(min_length=1)]
    audio_url: str | None
    evidence_ids: Annotated[list[StableId], AfterValidator(_unique)]
    review_status: Literal["approved", "draft"]
    version: RulesVersion


class GuidanceResponse(WireModel):
    items: list[GuidanceItem]
    warnings: list[str]


# ---- nearby and hospital detail ---------------------------------------------------------------
class NearbyRequest(WireModel):
    """Informational search. The limit does not constrain referral search."""

    origin: Coordinates
    limit: Annotated[int, Field(ge=1, le=MAX_NEARBY)]
    dataset_version: DatasetVersion


class OverlayField(WireModel):
    """One enrichment overlay field. Unknown is a value, not an absence. redistribution is always unresolved."""

    field: Annotated[str, Field(pattern=CODE_PATTERN)]
    value: str | None
    evidence_status: Literal["documented_in_source", "unknown", "conflicting"]
    source_ids: list[str]
    source_date: str | None
    redistribution: Literal["unresolved"]


class HospitalOverlay(WireModel):
    hospital_id: StableId
    attached: bool
    fields: list[OverlayField]


class OverlayBlock(WireModel):
    """Overlay view. Omitted (null) when HOSPITAL_OVERLAY_PATH is not configured."""

    state: Literal["configured", "unavailable"]
    hospitals: list[HospitalOverlay]


class NearbyResponse(WireModel):
    hospitals: list[Hospital]
    search_complete: bool
    dataset_version: DatasetVersion
    warnings: list[str]


class HospitalDetailsResponse(WireModel):
    hospital: Hospital
    evidence: list[EvidenceRecord]
    dataset_version: DatasetVersion


# Routes return these subclasses. The base models stay unchanged for the contract fixtures.
class NearbyResponseWithOverlay(NearbyResponse):
    overlay: OverlayBlock | None = None


class HospitalDetailsResponseWithOverlay(HospitalDetailsResponse):
    overlay: OverlayBlock | None = None


# ---- dataset ----------------------------------------------------------------------------------
class ManifestAsset(WireModel):
    filename: Annotated[str, Field(pattern=FILENAME_PATTERN)]
    url: str
    sha256: Annotated[str, Field(pattern=SHA256_PATTERN)]
    size_bytes: Annotated[int, Field(ge=0)]
    content_type: str


class DatasetManifest(WireModel):
    version: DatasetVersion
    schema_version: Literal["2.0.0"]
    generated_at: Timestamp
    source_cutoff: Timestamp | None
    hospital_count: Annotated[int, Field(ge=0)]
    district_count: Annotated[int, Field(ge=0, le=38)]
    synthetic: bool
    demo: bool
    assets: list[ManifestAsset]


# ---- system -----------------------------------------------------------------------------------
DependencyState = Literal["ready", "configured", "unavailable", "not_configured", "mock"]


class HealthServices(WireModel):
    database: DependencyState
    routing: DependencyState
    voice: DependencyState
    # Optional. Reported only in real mode. A None overlay is left out, so mock bodies keep three keys.
    overlay: DependencyState | None = Field(default=None, exclude_if=lambda value: value is None)


class HealthResponse(WireModel):
    status: Literal["ok", "degraded", "unavailable"]
    api_version: Literal["2.0"]
    dataset_version: str | None
    services: HealthServices


ApiErrorCode = Literal[
    "INVALID_REQUEST",
    "HOSPITAL_NOT_FOUND",
    "ASSET_NOT_FOUND",
    "DATASET_VERSION_MISMATCH",
    "RULES_VERSION_MISMATCH",
    "ROUTING_UNAVAILABLE",
    "PROVIDER_UNAVAILABLE",
    "REQUEST_TIMEOUT",
    "RATE_LIMITED",
    "INTERNAL_ERROR",
    "INCIDENT_NOT_FOUND",
    "STALE_REVISION",
    "PRECONDITION_FAILED",
]
API_ERROR_CODES: tuple[str, ...] = get_args(ApiErrorCode)


class ApiErrorBody(WireModel):
    code: ApiErrorCode
    message: Annotated[str, Field(min_length=1, max_length=300)]
    retryable: bool
    request_id: Annotated[str, Field(min_length=1, max_length=64)]
    details: dict[str, Any] = Field(default_factory=dict)


class ApiError(WireModel):
    """Standard error envelope. Every /v2 error uses this shape."""

    error: ApiErrorBody


# ---- incident workflow and handover (WS4). Request bodies only; responses are built by api.v2.incidents.
ContactStatus = Literal["with_patient", "reporting_for_someone", "not_with_patient"]
EmsStatusValue = Literal["requested", "on_the_way", "arrived", "not_known"]
RecordSource = Literal["user_reported", "ems_confirmed"]
ObservationStatus = Literal["reported", "confirmed", "unknown", "conflicting"]
AgeGroup = Literal["child", "adult", "older_adult", "unknown"]
ObservationValueInput = Annotated[str, Field(min_length=1, max_length=MAX_TEXT)] | int | float | bool | None
ShortText = Annotated[str, Field(min_length=1, max_length=120)]


class OriginLocation(WireModel):
    """Original incident location: a GPS fix or a manual landmark, always timestamped."""

    source: Literal["gps", "manual"]
    lat: Latitude | None = None
    lon: Longitude | None = None
    accuracy_m: Annotated[float | None, Field(ge=0)] = None
    landmark: Annotated[str | None, Field(min_length=1, max_length=200)] = None
    captured_at: Timestamp

    @model_validator(mode="after")
    def _check_location(self) -> OriginLocation:
        if (self.lat is None) != (self.lon is None):
            raise ValueError("lat and lon must be given together")
        if self.source == "gps" and self.lat is None:
            raise ValueError("a gps location needs lat and lon")
        if self.source == "manual" and not self.landmark:
            raise ValueError("a manual location needs a landmark")
        return self


class IncidentCreate(WireModel):
    dataset_version: DatasetVersion
    rules_version: RulesVersion
    contact_status: ContactStatus
    language: Language
    reporter_contact: Annotated[str | None, Field(min_length=3, max_length=40)] = None
    original_location: OriginLocation


class PatientCreate(WireModel):
    patient_id: StableId
    age_group: AgeGroup


class ObservationWrite(WireModel):
    code: ObservationCode
    value: ObservationValueInput
    status: ObservationStatus
    source: Literal["voice", "manual", "ems"]
    observed_at: Timestamp
    # 0 for a new observation; otherwise the revision the change is based on. Mismatch is STALE_REVISION.
    expected_revision: Annotated[int, Field(ge=0)]

    @model_validator(mode="after")
    def _check_value(self) -> ObservationWrite:
        if self.status == "unknown" and self.value is not None:
            raise ValueError("an unknown observation has no value; unknown is not absent")
        if self.status != "unknown" and self.value is None:
            raise ValueError("a reported, confirmed or conflicting observation needs a value")
        return self


class ObservationCorrection(ObservationWrite):
    reason: Annotated[str, Field(min_length=1, max_length=300)]
    expected_revision: Annotated[int, Field(ge=1)]


class EmsAdviceWrite(WireModel):
    advised_by: ShortText
    advised_at: Timestamp


class EmsStatusWrite(WireModel):
    status: EmsStatusValue | None = None
    source: RecordSource = "user_reported"
    confirmed_by: ShortText | None = None
    confirmed_at: Timestamp | None = None
    transport_advice: EmsAdviceWrite | None = None

    @model_validator(mode="after")
    def _check_source(self) -> EmsStatusWrite:
        if self.status is None and self.transport_advice is None:
            raise ValueError("give an ambulance status, a transport advice, or both")
        if self.source == "ems_confirmed":
            if self.confirmed_by is None or self.confirmed_at is None:
                raise ValueError("an EMS confirmation must record who confirmed and when")
        elif self.confirmed_by is not None or self.confirmed_at is not None:
            raise ValueError("only an ems_confirmed record can carry a confirmation")
        return self


class InstructionWrite(WireModel):
    """Who gave a destination instruction, in what role, with what label, and when."""

    given_by: ShortText
    role: Literal["ems", "professional"]
    source: RecordSource
    given_at: Timestamp


class DestinationWrite(WireModel):
    hospital_id: StableId
    # candidate: a hospital from the current referral result (user pick). instructed_override: EMS or professional.
    selection: Literal["candidate", "instructed_override"]
    instruction: InstructionWrite | None = None

    @model_validator(mode="after")
    def _check_selection(self) -> DestinationWrite:
        if self.selection == "instructed_override" and self.instruction is None:
            raise ValueError("an instructed override needs the instruction (who, when)")
        return self


class NavigationStartWrite(WireModel):
    fix: GeoFix


class NavigationUpdateWrite(WireModel):
    # Optional: a permission or network report can arrive without a new fix.
    fix: GeoFix | None = None
    permission: Literal["granted", "lost"] = "granted"
    network: Literal["online", "offline"] = "online"


class ArriveWrite(WireModel):
    fix: GeoFix | None = None


class CloseWrite(WireModel):
    reason: Annotated[str, Field(min_length=1, max_length=300)]


# ---- transport workflow additions (WS4, self-transport and referral run). Append-only. -----------
class ReferralRunWrite(WireModel):
    """Optional body for the Way 1 referral run. Care requirements are the caller's explicit choice."""

    care_requirements: CareRequirements | None = None


class SelfTransportStartWrite(WireModel):
    """Self-transport (no ambulance). The destination must be a current referral candidate, or an explicit
    hospital from the release. EMS advice is not required. The destination is user_directed, never EMS-authorised."""

    fix: GeoFix
    hospital_id: StableId
    selection: Literal["candidate", "dataset_hospital"]


class GuidanceRouteRequest(WireModel):
    """Body of POST /v2/guidance. Two forms, exactly one per request (see the model validator):

    - first-aid report: report and language. guidance_ids and rules_version are not allowed.
    - reviewed guidance: guidance_ids, language and rules_version. report is not allowed.
    """

    report: Annotated[str, Field(min_length=1, max_length=1000)] | None = None
    language: Language | None = None
    guidance_ids: Annotated[list[StableId], Field(min_length=1, max_length=20), AfterValidator(_unique)] | None = None
    rules_version: RulesVersion | None = None

    @model_validator(mode="after")
    def _one_form(self) -> "GuidanceRouteRequest":
        if self.report is not None:
            if self.guidance_ids is not None or self.rules_version is not None:
                raise ValueError("a first-aid report takes report and language only")
            if self.language is None:
                raise ValueError("language is required with a first-aid report")
            return self
        if self.guidance_ids is None or self.language is None or self.rules_version is None:
            raise ValueError("reviewed guidance needs guidance_ids, language and rules_version")
        return self

