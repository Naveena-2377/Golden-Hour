"""Pydantic 2 models for the Golden Hour 2.0 REST bodies. Owner: M2.

Mirrors contracts/v2/domain.schema.json. Bounds, enums and required fields come from the schema.
Every model forbids extra properties, as the schema does (additionalProperties: false). In particular
referralRequest rejects client-supplied care requirements.
"""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal, get_args

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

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


class ReferralCandidate(WireModel):
    hospital_id: StableId
    hospital_name: LocalizedText
    coordinates: Coordinates
    route: RouteEstimate
    matched_capabilities: Annotated[list[CapabilityCode], AfterValidator(_unique)]
    missing_capabilities: Annotated[list[CapabilityCode], AfterValidator(_unique)]
    unknown_capabilities: Annotated[list[CapabilityCode], AfterValidator(_unique)]
    availability_status: Literal["confirmed_available", "scheduled", "unavailable", "unknown", "stale"]
    evidence_ids: Annotated[list[StableId], AfterValidator(_unique)]
    reason_codes: Annotated[list[StableId], AfterValidator(_unique)]
    warnings: list[str]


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


class ReferralRequest(WireModel):
    """Client sends the patient and origin only. Care requirements are recomputed on the server."""

    incident_id: UUIDString
    incident_revision: Annotated[int, Field(ge=0)]
    patient: Patient
    origin: GeoFix
    dataset_version: DatasetVersion
    rules_version: RulesVersion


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


class NearbyResponse(WireModel):
    hospitals: list[Hospital]
    search_complete: bool
    dataset_version: DatasetVersion
    warnings: list[str]


class HospitalDetailsResponse(WireModel):
    hospital: Hospital
    evidence: list[EvidenceRecord]
    dataset_version: DatasetVersion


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
