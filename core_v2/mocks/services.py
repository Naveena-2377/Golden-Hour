"""Deterministic mock services for M2 integration. Owner: M1. Every output is labelled MOCK.

Inputs come from contracts/v2/fixtures (synthetic data only). The rules here are placeholders and are not
clinical logic. They exist so the gateway and the frontend can be tested end to end. Real logic replaces
these classes through dependency injection.
"""
from __future__ import annotations

import copy
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core_v2.errors import (
    DatasetVersionMismatch,
    HospitalNotFound,
    InvalidRequest,
    RoutingUnavailable,
    RulesVersionMismatch,
)
from core_v2.geo import haversine_m

Wire = dict[str, Any]

MOCK_DATASET_VERSION = "statewide-001"
MOCK_RULES_VERSION = "2.0-draft-001"
# Fixed clock keeps mock outputs reproducible. Scenario D (outage until 13:00Z) depends on it.
FIXED_NOW = "2026-12-19T10:00:00Z"
MOCK_SPEED_MPS = 9.0  # about 32 km/h. A placeholder, not a traffic model.
MOCK_UNREACHABLE = frozenset({"SYN-H-E"})  # scenario E: no road route from any origin


def default_fixtures_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "contracts" / "v2" / "fixtures"


def _load(directory: Path, name: str) -> Any:
    import json

    return json.loads((directory / name).read_text(encoding="utf-8"))


def _parse_utc(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


class MockRoutingClient:
    """Straight-line estimates labelled engine=mock. Never reports OSRM. Scenario E is unreachable."""

    def __init__(self, unreachable: frozenset[str] = MOCK_UNREACHABLE, now: str = FIXED_NOW) -> None:
        self.unreachable = unreachable
        self.now = now

    def estimate(self, origin: Mapping[str, float], destination: Mapping[str, Any]) -> Wire:
        hospital_id = destination["hospital_id"]
        if hospital_id in self.unreachable:
            raise RoutingUnavailable(f"MOCK: no road route to {hospital_id}")
        coords = destination.get("coordinates")
        if coords is None:
            raise RoutingUnavailable(f"MOCK: {hospital_id} has no usable coordinates")
        distance = haversine_m(origin["lat"], origin["lon"], coords["lat"], coords["lon"])
        duration = round(distance / MOCK_SPEED_MPS)
        arrival = datetime.fromtimestamp(_parse_utc(self.now).timestamp() + duration, tz=UTC)
        return {
            "duration_s": duration,
            "distance_m": round(distance),
            "calculated_at": self.now,
            "estimated_arrival_at": arrival.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "engine": "mock",
            "traffic_aware": False,
        }


class MockHospitalRepository:
    """Serves the eight synthetic scenarios (A to H) from the fixture file. Implements the HospitalRepository protocol."""

    def __init__(self, fixtures_dir: Path | None = None) -> None:
        directory = fixtures_dir or default_fixtures_dir()
        scenarios = _load(directory, "scenarios.synthetic.json")
        self.dataset_version: str = scenarios["dataset_version"]
        self._hospitals: dict[str, Wire] = {s["hospital"]["hospital_id"]: s["hospital"] for s in scenarios["scenarios"]}
        self._evidence: dict[str, Wire] = {e["evidence_id"]: e for e in scenarios["evidence"]}
        self._manifest: Wire = _load(directory, "dataset_manifest.synthetic.json")

    def get(self, hospital_id: str, dataset_version: str | None = None) -> Wire:
        if dataset_version is not None and dataset_version != self.dataset_version:
            raise DatasetVersionMismatch(f"release {dataset_version} is not active", details={"active": self.dataset_version})
        if hospital_id not in self._hospitals:
            raise HospitalNotFound(f"unknown hospital {hospital_id}")
        return copy.deepcopy(self._hospitals[hospital_id])

    def search(self, origin: Mapping[str, float], constraints: Mapping[str, Any]) -> list[Wire]:
        max_m = float(constraints.get("max_distance_m", 50_000))
        ranked: list[tuple[float, str, Wire]] = []
        for hospital in self._hospitals.values():
            coords = hospital.get("coordinates")
            if coords is None:  # unknown coordinates: directory only, never spatially searched
                continue
            distance = haversine_m(origin["lat"], origin["lon"], coords["lat"], coords["lon"])
            if distance <= max_m:
                ranked.append((distance, hospital["hospital_id"], hospital))
        ranked.sort(key=lambda item: (item[0], item[1]))
        return [copy.deepcopy(h) for _, _, h in ranked]

    def get_evidence(self, evidence_ids: Sequence[str]) -> list[Wire]:
        return [copy.deepcopy(self._evidence[i]) for i in evidence_ids if i in self._evidence]

    def get_manifest(self) -> Wire:
        return copy.deepcopy(self._manifest)


class MockAssessmentService:
    """Placeholder rule: breathing_difficulty decides urgency. MOCK RULE, NOT APPROVED, NOT CLINICAL."""

    def __init__(self, rules_version: str = MOCK_RULES_VERSION) -> None:
        self.rules_version = rules_version

    def evaluate(self, request: Mapping[str, Any]) -> Wire:
        if request["rules_version"] != self.rules_version:
            raise RulesVersionMismatch(f"rules {request['rules_version']} are not active", details={"active": self.rules_version})
        patient = request["patient"]
        usable = [
            o for o in patient["observations"]
            if o["code"] == "breathing_difficulty" and o["status"] in ("reported", "confirmed") and o["value"] is not None
        ]
        if usable and any(o["value"] is True for o in usable):
            # MOCK RULE: red needs an emergency department with CT (scenario A fails on CT).
            urgency, required, status, missing, next_q = "red", ["emergency_department", "ct"], "complete", [], None
        elif usable:
            urgency, required, status, missing, next_q = "yellow", ["emergency_department"], "complete", [], None
        else:
            urgency, required, status, missing, next_q = "unknown", [], "insufficient_information", ["breathing_difficulty"], "Q_BREATHING"
        profile = {
            "profile_id": f"CP-{patient['patient_id']}-{request['incident_revision']}",
            "patient_id": patient["patient_id"],
            "urgency": urgency,
            "required_capabilities": required,
            "preferred_capabilities": [],
            "rule_ids": ["MOCK-R1"],
            "rules_version": self.rules_version,
            "rule_status": "draft",
            "assessment_status": status,
        }
        return {
            "incident_id": request["incident_id"],
            "incident_revision": request["incident_revision"],
            "care_profile": profile,
            "missing_observation_codes": missing,
            "next_question_id": next_q,
            "guidance_ids": [],
        }


class MockReferralService:
    """Placeholder ranking over the synthetic scenarios. Implements the ReferralService protocol."""

    def __init__(
        self,
        repo: MockHospitalRepository,
        assessment: MockAssessmentService,
        routing: MockRoutingClient,
        dataset_version: str = MOCK_DATASET_VERSION,
        rules_version: str = MOCK_RULES_VERSION,
        clock: Callable[[], str] = lambda: FIXED_NOW,
    ) -> None:
        self.repo, self.assessment, self.routing = repo, assessment, routing
        self.dataset_version, self.rules_version, self.clock = dataset_version, rules_version, clock

    async def evaluate(self, request: Mapping[str, Any]) -> Wire:
        if "required_capabilities" in request or "preferred_capabilities" in request:
            raise InvalidRequest("care requirements are not accepted from the client; the server recomputes them")
        if request["dataset_version"] != self.dataset_version:
            raise DatasetVersionMismatch(f"release {request['dataset_version']} is not active", details={"active": self.dataset_version})
        if request["rules_version"] != self.rules_version:
            raise RulesVersionMismatch(f"rules {request['rules_version']} are not active", details={"active": self.rules_version})

        now = self.clock()
        result: Wire = {
            "incident_id": request["incident_id"],
            "incident_revision": request["incident_revision"],
            "patient_id": request["patient"]["patient_id"],
            "status": "no_eligible_candidate",
            "primary": None,
            "backups": [],
            "destination_authorized": False,
            "generated_at": now,
            "dataset_version": self.dataset_version,
            "rules_version": self.rules_version,
            "demo": True,
        }
        assessed = self.assessment.evaluate({
            "incident_id": request["incident_id"],
            "incident_revision": request["incident_revision"],
            "patient": request["patient"],
            "language": "en",
            "rules_version": self.rules_version,
        })
        profile = assessed["care_profile"]
        if profile["assessment_status"] != "complete":
            result["status"] = "insufficient_information"
            return result

        origin = request["origin"]
        eligible: list[tuple[int, str, Wire]] = []
        routing_failures = 0
        for hospital in self.repo.search(origin, {}):
            verdict = self._screen(hospital, profile["required_capabilities"], now)
            if verdict is None:
                continue
            try:
                route = self.routing.estimate(origin, hospital)
            except RoutingUnavailable:
                routing_failures += 1
                continue
            eligible.append((route["duration_s"], hospital["hospital_id"], self._candidate(hospital, route, verdict)))

        eligible.sort(key=lambda item: (item[0], item[1]))
        if not eligible:
            result["status"] = "routing_unavailable" if routing_failures else "no_eligible_candidate"
            return result
        candidates = [c for _, _, c in eligible]
        candidates[0]["reason_codes"] = ["MOCK_NEAREST_ELIGIBLE"]
        for c in candidates[1:]:
            c["reason_codes"] = ["MOCK_ELIGIBLE_BACKUP"]
        result["status"] = "candidates_found"
        result["primary"] = candidates[0]
        result["backups"] = candidates[1:3]
        return result

    def _screen(self, hospital: Wire, required: list[str], now: str) -> dict[str, str] | None:
        """Return availability per required capability, or None when the hospital is not eligible."""
        caps = {c["capability_code"]: c for c in hospital["capabilities"]}
        availability: dict[str, str] = {}
        for code in required:
            cap = caps.get(code)
            if cap is None or cap["status"] == "absent":
                return None  # missing
            if cap["status"] != "documented":
                return None  # unknown or conflicting is never treated as present
            record = next((a for a in hospital["availability"] if a["capability_code"] == code), None)
            if record and record["status"] == "unavailable":
                expires = record["expires_at"]
                if expires is None or _parse_utc(now) < _parse_utc(expires):
                    return None  # outage still in force
            availability[code] = record["status"] if record else "unknown"
        overall = "unknown" if any(v != "confirmed_available" for v in availability.values()) else "confirmed_available"
        return {"availability_status": overall}

    def _candidate(self, hospital: Wire, route: Wire, verdict: dict[str, str]) -> Wire:
        return {
            "hospital_id": hospital["hospital_id"],
            "hospital_name": copy.deepcopy(hospital["name"]),
            "coordinates": copy.deepcopy(hospital["coordinates"]),
            "route": route,
            "matched_capabilities": [c["capability_code"] for c in hospital["capabilities"] if c["status"] == "documented"],
            "missing_capabilities": [],
            "unknown_capabilities": [],
            "availability_status": verdict["availability_status"],
            "evidence_ids": list(hospital["evidence_ids"]),
            "reason_codes": [],
            "warnings": ["MOCK: straight-line route estimate, not OSRM"],
        }


class MockNavigationService:
    """Straight-line two-point geometry labelled MOCK. Implements the NavigationService protocol."""

    def __init__(self, repo: MockHospitalRepository, routing: MockRoutingClient,
                 dataset_version: str = MOCK_DATASET_VERSION, clock: Callable[[], str] = lambda: FIXED_NOW) -> None:
        self.repo, self.routing, self.dataset_version, self.clock = repo, routing, dataset_version, clock

    async def get_route(self, request: Mapping[str, Any]) -> Wire:
        if request["dataset_version"] != self.dataset_version:
            raise DatasetVersionMismatch(f"release {request['dataset_version']} is not active", details={"active": self.dataset_version})
        destination = self.repo.get(request["destination_hospital_id"], self.dataset_version)
        origin = request["origin"]
        estimate = self.routing.estimate(origin, destination)
        return {
            "route_id": f"RT-MOCK-{destination['hospital_id']}",
            "destination_hospital_id": destination["hospital_id"],
            "geometry": {
                "type": "LineString",
                "coordinates": [[origin["lon"], origin["lat"]],
                                [destination["coordinates"]["lon"], destination["coordinates"]["lat"]]],
            },
            "estimate": estimate,
            "maneuvers": [],
            "generated_at": self.clock(),
            "warnings": ["MOCK: straight-line geometry, not a road route. No turn-by-turn guidance."],
        }


class MockGuidanceService:
    """Draft placeholders only. In non-demo mode it returns no content, because no content is approved."""

    def __init__(self, rules_version: str = MOCK_RULES_VERSION, demo: bool = True) -> None:
        self.rules_version, self.demo = rules_version, demo

    def retrieve(self, request: Mapping[str, Any]) -> Wire:
        if request["rules_version"] != self.rules_version:
            raise RulesVersionMismatch(f"rules {request['rules_version']} are not active", details={"active": self.rules_version})
        if not self.demo:
            return {"items": [], "warnings": ["No approved guidance content is available in this build"]}
        items = [{
            "guidance_id": gid,
            "language": request["language"],
            "text": "MOCK DRAFT: not approved content. Replace after clinical review.",
            "audio_url": None,
            "evidence_ids": [],
            "review_status": "draft",
            "version": self.rules_version,
        } for gid in request["guidance_ids"]]
        return {"items": items, "warnings": ["DRAFT content shown in demo mode"]}
