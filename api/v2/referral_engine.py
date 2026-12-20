"""Real referral engine: explicit care requirements, capability comparison, progressive search, road ETA. Owner: M2 (WS2).

Pipeline (docs/v2/06_WORKFLOWS.md section 4, docs/v2/13_PRODUCT_RULES_V2.md section 8):
1. Care requirements come only from the caller (ReferralRequest.care_requirements), validated against the
   capability vocabulary in config/v2/capabilities.yaml. They are never inferred from patient observations
   and never produced by a language model. Patient observations are not read by this engine.
2. Candidate discovery: the release repository search, progressively expanded through the radius steps in
   config/v2/referral.yaml. The search stops at the first step with an eligible hospital.
3. Capability comparison per hospital and requirement. Evidence comes from the release database and,
   when configured, the local enrichment overlay (api/v2/enrichment.py):
   - documented with evidence  -> matched, evidence IDs shown
   - absent with evidence      -> excluded, capability_absent
   - conflicting (either source) -> excluded, capability_conflicting, both sources listed
   - unknown, no row, or a status without evidence -> excluded, capability_unknown
   No evidence is never treated as absent.
4. Road ETA from OSRM (api/v2/routing_osrm.py). When routing is unreachable the candidate stays with
   eta_status "unavailable". A straight-line distance is never shown as an ETA. Distance only orders the list.
   OSRM "no road route" excludes that hospital as route_unavailable.
5. Clinical gate. CLINICAL_RULES_APPROVED=false (the default): clinical_rules "not_approved", the ranked
   candidates and exclusions are returned, and no primary is designated. CLINICAL_RULES_APPROVED=true is
   honoured only when an approved rules file exists and validates. Otherwise the request fails closed with a
   503 that names the missing approval. No protocol choice is coded here.

destination_authorized is always false. The engine never authorises transport. Nothing is invented: when no
hospital qualifies, the result is no_eligible_candidate with a professional-review message and no hospital.
"""

from __future__ import annotations

import asyncio
import copy
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from typing import Any

import yaml

from api.v2.errors import ServiceNotConfigured
from api.v2.release_manifest import REPO_ROOT
from api.v2.repository import MAX_SEARCH_DISTANCE_M
from core_v2.errors import (
    DatasetVersionMismatch,
    InvalidRequest,
    RoutingUnavailable,
    RulesVersionMismatch,
)
from core_v2.geo import haversine_m

Wire = dict[str, Any]

CONFIG_DIR = REPO_ROOT / "config" / "v2"
VOCABULARY_PATH = CONFIG_DIR / "capabilities.yaml"
REFERRAL_CONFIG_PATH = CONFIG_DIR / "referral.yaml"
RULES_PATH = CONFIG_DIR / "rules.yaml"
APPROVED_RULES_PATH = CONFIG_DIR / "clinical" / "referral_rules.approved.yaml"

NOT_APPROVED = "not_approved"
APPROVED = "approved"
ROAD_RANKING_RULE = "road_eta_then_distance"  # the only ranking the approved file may name (mechanics)
NO_ROUTE_PREFIX = "no road route"  # OsrmRoutingClient message when OSRM answers with no road route
REQUIREMENTS_SOURCE = "user_selected"

# Overlay fields that name one capability each. Only documented, non-empty overlay values become positive
# evidence. The overlay has no absent status, so it never produces an absence.
OVERLAY_FIELD_TO_CAPABILITY = {"ct_scanner_centre": "ct", "mri_centre": "mri"}
# CMCHIS EDC annexure rows (scripts/v2/enrich_edc_evidence.py) store the capability code as the overlay field.
# Only codes that the EDC script can write are listed here. Their limitation rows never reach this mapping.
OVERLAY_FIELD_TO_CAPABILITY.update({
    code: code
    for code in (
        "ct", "mri", "icu", "ventilator", "operation_theatre", "emergency_department", "blood_storage",
        "xray", "ultrasound", "neurosurgery", "vascular_surgeries", "plastic_surgery",
        "cardiothoracic_surgeries", "general_medicine", "general_surgery", "anaesthesia", "orthopaedics",
    )
})

READINESS_WARNING = (
    "Capability is documented in the static release. Live readiness, schedules and outages are not confirmed in this build."
)
ETA_UNAVAILABLE_ROUTING = "ETA unavailable: road routing did not respond."
ETA_UNAVAILABLE_LIMIT = "ETA unavailable: road ETA not computed for this request (routing limit reached)."
INSUFFICIENT_MESSAGE = "No care requirements were selected. Select the required services to compare hospitals."
NO_ELIGIBLE_MESSAGE = (
    "No hospital in the searched area has documented evidence for every selected care requirement. "
    "No destination is suggested. Professional review is required now."
)
NOT_APPROVED_MESSAGE = (
    "Clinical referral rules are not approved in this build. The candidates and exclusions are decision support only. "
    "No primary destination is designated. A professional must decide."
)
ROUTING_UNAVAILABLE_MESSAGE = (
    "Road routing is unavailable, so no road ETA can be shown. Candidates are not ranked by ETA. "
    "A professional must decide."
)
PLAIN_WORDS = {
    "capability_absent": "{code}: a source explicitly records this capability as absent.",
    "capability_unknown": "{code}: no documented evidence either way. Unknown is not treated as absent.",
    "capability_conflicting": "{code}: sources disagree. Both sources are listed. The capability is not treated as present.",
    "route_unavailable": "OSRM found no road route from the incident origin to this hospital. It is not a candidate.",
}
ROUTE_UNAVAILABLE_PLAIN = PLAIN_WORDS["route_unavailable"]


class ReferralConfigError(ValueError):
    """The referral mechanics config or vocabulary is malformed. Raised at startup."""


@dataclass(frozen=True)
class ReferralConfig:
    radii_m: tuple[float, ...]
    max_route_checks: int
    max_ranked_candidates: int
    max_exclusions_listed: int


@lru_cache(maxsize=4)
def load_capability_codes(path: Path = VOCABULARY_PATH) -> frozenset[str]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    codes = [item["code"] for item in (data or {}).get("capabilities", [])]
    if not codes:
        raise ReferralConfigError("capability vocabulary has no codes")
    return frozenset(codes)


def load_referral_config(path: Path = REFERRAL_CONFIG_PATH) -> ReferralConfig:
    search = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("search") or {}
    radii = tuple(float(r) for r in search.get("radii_m") or ())
    if not radii or any(b <= a for a, b in pairwise(radii)):
        raise ReferralConfigError("search.radii_m must be a non-empty, strictly ascending list")
    if not 0 < radii[-1] <= MAX_SEARCH_DISTANCE_M:
        raise ReferralConfigError(f"search.radii_m maximum must be in (0, {MAX_SEARCH_DISTANCE_M:.0f}]")
    values = {}
    for key in ("max_route_checks", "max_ranked_candidates", "max_exclusions_listed"):
        value = search.get(key)
        if not isinstance(value, int) or value < 0:
            raise ReferralConfigError(f"search.{key} must be a non-negative integer")
        values[key] = value
    return ReferralConfig(radii_m=radii, **values)


def load_rules_version(path: Path = RULES_PATH) -> str:
    version = (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("version") or {}
    value = version.get("rules_version")
    if not isinstance(value, str) or not value:
        raise ReferralConfigError("rules.yaml has no version.rules_version")
    return value


def _rules_unavailable(reason: str) -> ServiceNotConfigured:
    return ServiceNotConfigured(
        f"Referral primary recommendation is disabled because {reason}. Nothing is designated (fail closed).",
        details={"dependency": "approved referral rules"},
    )


@dataclass(frozen=True)
class ClinicalGate:
    """Decides whether a primary may be designated. Fails closed when approval is requested without rules."""

    approval_requested: bool
    rules_version: str
    approved_rules_path: Path = APPROVED_RULES_PATH

    def resolve(self) -> str:
        if not self.approval_requested:
            return NOT_APPROVED
        if not self.approved_rules_path.is_file():
            raise _rules_unavailable("CLINICAL_RULES_APPROVED is true but no approved referral rules file is installed")
        try:
            data = yaml.safe_load(self.approved_rules_path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise _rules_unavailable("the approved referral rules file cannot be read") from exc
        if not isinstance(data, dict):
            raise _rules_unavailable("the approved referral rules file is not a mapping")
        approval = data.get("approval")
        if not isinstance(approval, dict) or approval.get("status") != "approved":
            raise _rules_unavailable("the referral rules file does not record a clinical approval")
        if data.get("rules_version") != self.rules_version:
            raise _rules_unavailable("the approved rules version does not match the active rules version")
        if (data.get("ranking") or {}).get("rule") != ROAD_RANKING_RULE:
            raise _rules_unavailable("the approved rules name a ranking rule this build does not implement")
        return APPROVED


@dataclass
class _Verdict:
    matched: list[str] = field(default_factory=list)
    evidence_ids: list[str] = field(default_factory=list)
    reasons: list[Wire] = field(default_factory=list)

    @property
    def eligible(self) -> bool:
        return not self.reasons


def _resolve_sources(sources: list[tuple[str, list[str]]]) -> tuple[str, list[str]]:
    """Combine capability claims from several sources into one status and its evidence IDs.

    A documented or absent claim counts only with evidence. Any conflicting source, or documented and absent
    together, is conflicting. Everything else is unknown.
    """
    everything = sorted({eid for _, ids in sources for eid in ids})
    claims: dict[str, list[str]] = {}
    conflict = False
    for status, ids in sources:
        if status == "conflicting":
            conflict = True
        elif status in ("documented", "absent") and ids:
            claims.setdefault(status, []).extend(ids)
    if conflict or len(claims) == 2:
        return "conflicting", everything
    if "documented" in claims:
        return "documented", sorted(set(claims["documented"]))
    if "absent" in claims:
        return "absent", sorted(set(claims["absent"]))
    return "unknown", everything


class RealReferralService:
    """Implements core_v2.interfaces.ReferralService over the release repository and OSRM routing."""

    def __init__(
        self,
        repo: Any,
        routing: Any,
        *,
        dataset_version: str,
        rules_version: str,
        gate: ClinicalGate,
        config: ReferralConfig,
        capability_codes: frozenset[str],
        overlay: Callable[[], Any] | None = None,
        clock: Callable[[], str] | None = None,
    ) -> None:
        self.repo, self.routing = repo, routing
        self.dataset_version, self.rules_version = dataset_version, rules_version
        self.gate, self.config, self.capability_codes = gate, config, capability_codes
        self.overlay = overlay
        self.clock = clock or (lambda: datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))

    async def evaluate(self, request: Mapping[str, Any]) -> Wire:
        # Routing uses a blocking HTTP client. Keep the event loop free while it waits.
        return await asyncio.to_thread(self._evaluate, request)

    # ---- request handling -----------------------------------------------------------------------
    def _evaluate(self, request: Mapping[str, Any]) -> Wire:
        if "required_capabilities" in request or "preferred_capabilities" in request:
            raise InvalidRequest("care requirements are not accepted in those fields; use care_requirements")
        if request["dataset_version"] != self.dataset_version:
            raise DatasetVersionMismatch(
                f"release {request['dataset_version']} is not active", details={"active": self.dataset_version}
            )
        if request["rules_version"] != self.rules_version:
            raise RulesVersionMismatch(
                f"rules {request['rules_version']} are not active", details={"active": self.rules_version}
            )
        clinical_rules = self.gate.resolve()  # fail closed before any work when approval is requested

        manifest = self.repo.get_manifest()
        result: Wire = {
            "incident_id": request["incident_id"],
            "incident_revision": request["incident_revision"],
            "patient_id": request["patient"]["patient_id"],
            "status": "insufficient_information",
            "primary": None,
            "backups": [],
            "destination_authorized": False,
            "generated_at": self.clock(),
            "dataset_version": self.dataset_version,
            "rules_version": self.rules_version,
            "demo": bool(manifest.get("demo", False)),
            "clinical_rules": clinical_rules,
            "care_requirements": None,
            "eligible_count": 0,
            "candidates": [],
            "exclusions": [],
            "exclusion_count": 0,
            "search": None,
            "review_message": None,
        }

        requirements = request.get("care_requirements")
        if requirements is None:
            result["review_message"] = INSUFFICIENT_MESSAGE
            return result
        codes = list(requirements["codes"])
        if any(code not in self.capability_codes for code in codes):
            raise InvalidRequest("care_requirements contains codes outside the capability vocabulary")
        result["care_requirements"] = {"codes": codes, "requirements_source": REQUIREMENTS_SOURCE}

        origin = request["origin"]
        pool = self.repo.search(
            origin, {"max_distance_m": self.config.radii_m[-1], "dataset_version": self.dataset_version}
        )
        scored = []
        for hospital in pool:
            coords = hospital["coordinates"]
            distance = haversine_m(origin["lat"], origin["lon"], coords["lat"], coords["lon"])
            scored.append((distance, hospital, self._compare(hospital, codes)))
        scored.sort(key=lambda item: (item[0], item[1]["hospital_id"]))

        # Progressive search: stop at the first radius step that has an eligible hospital.
        tried: list[float] = []
        eligible: list[tuple[float, Wire, _Verdict]] = []
        for radius in self.config.radii_m:
            tried.append(radius)
            eligible = [item for item in scored if item[0] <= radius and item[2].eligible]
            if eligible:
                break
        final_radius = tried[-1]
        result["search"] = {
            "radii_m_tried": tried,
            "final_radius_m": final_radius,
            "max_radius_m": self.config.radii_m[-1],
            "reached_max_radius": final_radius == self.config.radii_m[-1],
            "eligible_found": bool(eligible),
        }

        ranked, route_exclusions = self._rank(origin, eligible)
        exclusions = [
            self._exclusion(hospital, verdict)
            for distance, hospital, verdict in scored
            if distance <= final_radius and not verdict.eligible
        ] + route_exclusions
        result["exclusion_count"] = len(exclusions)
        result["exclusions"] = exclusions[: self.config.max_exclusions_listed]
        result["eligible_count"] = len(ranked)

        if not ranked:
            result["status"] = "no_eligible_candidate"
            result["review_message"] = NO_ELIGIBLE_MESSAGE
        elif clinical_rules == NOT_APPROVED:
            result["status"] = "professional_review_required"
            result["review_message"] = NOT_APPROVED_MESSAGE
            result["candidates"] = ranked[: self.config.max_ranked_candidates]
        else:
            with_eta = [c for c in ranked if c["eta_status"] == "road_estimate"]
            if not with_eta:
                result["status"] = "routing_unavailable"
                result["review_message"] = ROUTING_UNAVAILABLE_MESSAGE
                result["candidates"] = ranked[: self.config.max_ranked_candidates]
            else:
                result["status"] = "candidates_found"
                result["primary"] = with_eta[0]
                result["backups"] = [c for c in ranked if c is not with_eta[0]][:2]
        return result

    # ---- capability comparison ------------------------------------------------------------------
    def _compare(self, hospital: Wire, codes: list[str]) -> _Verdict:
        release = {c["capability_code"]: c for c in hospital.get("capabilities", [])}
        overlay = self._overlay_facts(hospital["hospital_id"])
        verdict = _Verdict()
        for code in codes:
            sources: list[tuple[str, list[str]]] = []
            record = release.get(code)
            if record is not None:
                sources.append((record["status"], list(record.get("evidence_ids", []))))
            if code in overlay:
                sources.append(overlay[code])
            status, evidence = _resolve_sources(sources)
            if status == "documented":
                verdict.matched.append(code)
                verdict.evidence_ids.extend(evidence)
                continue
            reason = f"capability_{status}"  # unknown, absent or conflicting
            verdict.reasons.append({
                "capability_code": code,
                "reason_code": reason,
                "plain_words": PLAIN_WORDS[reason].format(code=code),
                "evidence_ids": evidence,
            })
        verdict.evidence_ids = sorted(set(verdict.evidence_ids))
        return verdict

    def _overlay_facts(self, hospital_id: str) -> dict[str, tuple[str, list[str]]]:
        if self.overlay is None:
            return {}
        index = self.overlay()
        facts: dict[str, tuple[str, list[str]]] = {}
        for item in index.fields_for(hospital_id):
            code = OVERLAY_FIELD_TO_CAPABILITY.get(item.field)
            if code is None:
                continue
            ids = [f"overlay:{source}" for source in item.source_ids]
            if item.evidence_status == "conflicting":
                facts[code] = ("conflicting", ids)
            elif item.evidence_status == "documented_in_source" and item.value not in (None, "", "0"):
                facts[code] = ("documented", ids)
            else:
                facts[code] = ("unknown", ids)
        return facts

    def _exclusion(self, hospital: Wire, verdict: _Verdict) -> Wire:
        return {
            "hospital_id": hospital["hospital_id"],
            "hospital_name": copy.deepcopy(hospital["name"]),
            "reasons": copy.deepcopy(verdict.reasons),
        }

    # ---- road ETA and ordering ------------------------------------------------------------------
    def _rank(
        self, origin: Mapping[str, Any], eligible: list[tuple[float, Wire, _Verdict]]
    ) -> tuple[list[Wire], list[Wire]]:
        """Return candidates ordered by road ETA (unavailable ETAs last), plus route exclusions."""
        routed: list[tuple[tuple, Wire]] = []
        route_exclusions: list[Wire] = []
        routing_ok = True
        checks = 0
        for distance, hospital, verdict in eligible:
            estimate: Wire | None = None
            note = ETA_UNAVAILABLE_LIMIT
            if not routing_ok:
                note = ETA_UNAVAILABLE_ROUTING
            elif checks < self.config.max_route_checks:
                checks += 1
                try:
                    estimate = self.routing.estimate(origin, hospital)
                except RoutingUnavailable as exc:
                    if str(exc).startswith(NO_ROUTE_PREFIX):
                        route_exclusions.append({
                            "hospital_id": hospital["hospital_id"],
                            "hospital_name": copy.deepcopy(hospital["name"]),
                            "reasons": [{
                                "capability_code": None,
                                "reason_code": "route_unavailable",
                                "plain_words": ROUTE_UNAVAILABLE_PLAIN,
                                "evidence_ids": list(verdict.evidence_ids),
                            }],
                        })
                        continue
                    routing_ok = False  # routing service is down: stop calling it for this request
                    note = ETA_UNAVAILABLE_ROUTING
            key = (0, estimate["duration_s"], hospital["hospital_id"]) if estimate else (1, distance, hospital["hospital_id"])
            routed.append((key, self._candidate(hospital, verdict, estimate, note)))
        routed.sort(key=lambda item: item[0])
        return [wire for _, wire in routed], route_exclusions

    def _candidate(self, hospital: Wire, verdict: _Verdict, estimate: Wire | None, note: str) -> Wire:
        warnings = [READINESS_WARNING]
        if estimate is None:
            warnings.append(note)
        return {
            "hospital_id": hospital["hospital_id"],
            "hospital_name": copy.deepcopy(hospital["name"]),
            "coordinates": copy.deepcopy(hospital["coordinates"]),
            "route": estimate,
            "eta_status": "road_estimate" if estimate else "unavailable",
            "matched_capabilities": list(verdict.matched),
            "missing_capabilities": [],
            "unknown_capabilities": [],
            "availability_status": "unknown",
            "evidence_ids": list(verdict.evidence_ids),
            "reason_codes": ["CAPABILITY_DOCUMENTED", "ROAD_ETA_OSRM" if estimate else "ETA_UNAVAILABLE"],
            "warnings": warnings,
        }


def build_real_referral_service(
    repo: Any,
    routing: Any,
    *,
    dataset_version: str,
    clinical_rules_approved: bool,
    overlay: Callable[[], Any] | None = None,
) -> RealReferralService:
    """Wire the engine from config/v2. Startup fails on malformed mechanics config."""
    rules_version = load_rules_version()
    return RealReferralService(
        repo,
        routing,
        dataset_version=dataset_version,
        rules_version=rules_version,
        gate=ClinicalGate(approval_requested=clinical_rules_approved, rules_version=rules_version),
        config=load_referral_config(),
        capability_codes=load_capability_codes(),
        overlay=overlay,
    )
