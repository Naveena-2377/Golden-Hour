"""Referral engine unit tests on synthetic release databases and fake routing. Owner: M2 (WS2).

Covers: capability comparison (documented, unknown, conflicting, absent), no evidence never treated as
absent, progressive radius, no_eligible_candidate, routing down means ETA unavailable, no road route,
the clinical approval gate (fail closed), and care requirements that are never inferred from observations.
No clinical logic is asserted. Routing is faked; OSRM is never called.
"""

from __future__ import annotations

import asyncio
import copy
from pathlib import Path

import pytest
import yaml
from referral_builder import DATASET, ORIGIN_LAT, ORIGIN_LON, RULES, TS, build_release

from api.v2.errors import ServiceNotConfigured
from api.v2.models import ReferralResult
from api.v2.referral_engine import (
    ETA_UNAVAILABLE_LIMIT,
    ETA_UNAVAILABLE_ROUTING,
    NO_ELIGIBLE_MESSAGE,
    ClinicalGate,
    RealReferralService,
    ReferralConfig,
    load_capability_codes,
    load_referral_config,
    load_rules_version,
)
from api.v2.release_manifest import REPO_ROOT
from api.v2.repository import SqliteHospitalRepository
from core_v2.errors import (
    DatasetVersionMismatch,
    InvalidRequest,
    RoutingUnavailable,
    RulesVersionMismatch,
)

INCIDENT = "3f2a9c1e-7b4d-4e8a-9c2f-1a5b6c7d8e90"
TEST_CONFIG = ReferralConfig(radii_m=(10_000.0, 25_000.0, 50_000.0), max_route_checks=15,
                             max_ranked_candidates=20, max_exclusions_listed=200)


class FakeRouting:
    """Stands in for OsrmRoutingClient. Records calls. Never touches the network."""

    def __init__(self, durations: dict[str, float] | None = None, error: Exception | None = None,
                 errors_by_id: dict[str, Exception] | None = None) -> None:
        self.durations = durations or {}
        self.error = error
        self.errors_by_id = errors_by_id or {}
        self.calls: list[str] = []

    def estimate(self, origin, destination):
        hid = destination["hospital_id"]
        self.calls.append(hid)
        if self.error is not None:
            raise self.error
        if hid in self.errors_by_id:
            raise self.errors_by_id[hid]
        seconds = float(self.durations.get(hid, 600.0))
        return {"duration_s": seconds, "distance_m": seconds * 10, "calculated_at": TS,
                "estimated_arrival_at": TS, "engine": "osrm", "traffic_aware": False}


class FakeOverlayIndex:
    """Stands in for api.v2.enrichment.OverlayIndex. Only fields_for is used by the engine."""

    def __init__(self, fields: dict[str, list]) -> None:
        self.fields = fields

    def fields_for(self, hospital_id: str):
        return list(self.fields.get(hospital_id, []))


def overlay_field(name: str, value, status: str, source_ids=("SRC-OV1",)):
    from api.v2.enrichment import OverlayField

    return OverlayField(field=name, value=value, evidence_status=status, source_ids=tuple(source_ids))


def write_approved_rules(path: Path, *, status="approved", rules_version=RULES, rule="road_eta_then_distance") -> Path:
    path.write_text(yaml.safe_dump({
        "approval": {"status": status, "reference": "synthetic test fixture"},
        "rules_version": rules_version,
        "ranking": {"rule": rule},
    }), encoding="utf-8")
    return path


def make_service(db: Path, routing, tmp_path: Path, *, approved: bool = False, rules_path: Path | None = None,
                 overlay=None, config: ReferralConfig = TEST_CONFIG) -> RealReferralService:
    gate = ClinicalGate(approval_requested=approved, rules_version=RULES,
                        approved_rules_path=rules_path or (tmp_path / "missing-approved-rules.yaml"))
    return RealReferralService(
        SqliteHospitalRepository(db), routing, dataset_version=DATASET, rules_version=RULES, gate=gate,
        config=config, capability_codes=load_capability_codes(), overlay=overlay, clock=lambda: TS,
    )


def request(codes=("ct",), observations=None, **overrides) -> dict:
    body = {
        "incident_id": INCIDENT,
        "incident_revision": 1,
        "patient": {"patient_id": "P1", "age_group": "adult", "observations": observations or []},
        "origin": {"lat": ORIGIN_LAT, "lon": ORIGIN_LON, "captured_at": TS, "source": "gps"},
        "dataset_version": DATASET,
        "rules_version": RULES,
    }
    if codes is not None:
        body["care_requirements"] = {"codes": list(codes), "requirements_source": "user_selected"}
    body.update(overrides)
    return body


def run(service: RealReferralService, body: dict) -> dict:
    result = asyncio.run(service.evaluate(body))
    # Every output must be a valid wire result and must never authorise a destination.
    ReferralResult.model_validate(copy.deepcopy(result))
    assert result["destination_authorized"] is False
    return result


def hospital(hid: str, km: float, caps: dict | None = None, name: str | None = None) -> dict:
    return {"hospital_id": hid, "km": km, "name": name or f"Synthetic {hid}", "caps": caps or {}}


def documented(ev: str) -> tuple:
    return ("documented", [ev])


@pytest.fixture
def make_db(tmp_path):
    def _make(hospitals, name="release.db"):
        return build_release(tmp_path / name, hospitals)
    return _make


def excluded_reasons(result: dict, hid: str) -> list[dict]:
    for item in result["exclusions"]:
        if item["hospital_id"] == hid:
            return item["reasons"]
    return []


def capability_reasons(result: dict, hid: str) -> list[str]:
    return [r["reason_code"] for r in excluded_reasons(result, hid) if r["capability_code"] is not None]


# ---- capability comparison ------------------------------------------------------------------------
def test_documented_capability_is_eligible_with_evidence_ids(make_db, tmp_path):
    db = make_db([hospital("H-DOC", 5, {"ct": documented("EV-DOC")})])
    result = run(make_service(db, FakeRouting(), tmp_path, config=TEST_CONFIG), request())
    assert result["status"] == "professional_review_required"  # approval is off by default
    candidate = result["candidates"][0]
    assert candidate["hospital_id"] == "H-DOC"
    assert candidate["matched_capabilities"] == ["ct"]
    assert candidate["evidence_ids"] == ["EV-DOC"]
    assert result["exclusions"] == []


def test_unknown_capability_is_excluded_as_capability_unknown(make_db, tmp_path):
    db = make_db([hospital("H-UNK", 5, {"ct": ("unknown", ["EV-UNK"])})])
    result = run(make_service(db, FakeRouting(), tmp_path), request())
    assert result["status"] == "no_eligible_candidate"
    assert capability_reasons(result, "H-UNK") == ["capability_unknown"]
    reason = excluded_reasons(result, "H-UNK")[0]
    assert "Unknown is not treated as absent" in reason["plain_words"]
    assert reason["evidence_ids"] == ["EV-UNK"]


def test_conflicting_capability_is_excluded_with_both_sources(make_db, tmp_path):
    db = make_db([hospital("H-CONF", 5, {"ct": ("conflicting", ["EV-1", "EV-2"])})])
    result = run(make_service(db, FakeRouting(), tmp_path), request())
    assert capability_reasons(result, "H-CONF") == ["capability_conflicting"]
    assert excluded_reasons(result, "H-CONF")[0]["evidence_ids"] == ["EV-1", "EV-2"]
    assert result["eligible_count"] == 0


def test_overlay_disagreeing_with_release_absent_is_conflicting_with_both_sources(make_db, tmp_path):
    db = make_db([hospital("H-OV", 5, {"ct": ("absent", ["EV-REL"])})])
    overlay = lambda: FakeOverlayIndex({"H-OV": [overlay_field("ct_scanner_centre", "1", "documented_in_source", ["SRC-OV1"])]})
    result = run(make_service(db, FakeRouting(), tmp_path, overlay=overlay), request())
    assert capability_reasons(result, "H-OV") == ["capability_conflicting"]
    assert excluded_reasons(result, "H-OV")[0]["evidence_ids"] == ["EV-REL", "overlay:SRC-OV1"]


def test_overlay_documented_value_makes_an_unknown_release_capability_eligible(make_db, tmp_path):
    db = make_db([hospital("H-OVOK", 5, {"ct": ("unknown", [])})])
    overlay = lambda: FakeOverlayIndex({"H-OVOK": [overlay_field("ct_scanner_centre", "1", "documented_in_source", ["SRC-OV1"])]})
    result = run(make_service(db, FakeRouting(), tmp_path, overlay=overlay), request())
    assert result["candidates"][0]["hospital_id"] == "H-OVOK"
    assert result["candidates"][0]["evidence_ids"] == ["overlay:SRC-OV1"]


def test_absent_with_explicit_evidence_is_excluded_as_capability_absent(make_db, tmp_path):
    db = make_db([hospital("H-ABS", 5, {"ct": ("absent", ["EV-ABS"])})])
    result = run(make_service(db, FakeRouting(), tmp_path), request())
    assert capability_reasons(result, "H-ABS") == ["capability_absent"]
    assert excluded_reasons(result, "H-ABS")[0]["evidence_ids"] == ["EV-ABS"]


def test_no_evidence_is_never_treated_as_absent(make_db, tmp_path):
    db = make_db([
        hospital("H-NOEV", 3, {"ct": ("absent", [])}),          # absent with no evidence
        hospital("H-NOROW", 4, {}),                              # no capability record at all
        hospital("H-NOSTATUSEV", 6, {"ct": ("documented", [])}), # documented without evidence
    ])
    result = run(make_service(db, FakeRouting(), tmp_path), request())
    for hid in ("H-NOEV", "H-NOROW", "H-NOSTATUSEV"):
        assert capability_reasons(result, hid) == ["capability_unknown"], hid
    assert result["eligible_count"] == 0


def test_all_selected_requirements_must_be_documented(make_db, tmp_path):
    db = make_db([hospital("H-PART", 5, {"ct": documented("EV-CT"), "mri": ("unknown", [])})])
    result = run(make_service(db, FakeRouting(), tmp_path), request(codes=["ct", "mri"]))
    assert result["eligible_count"] == 0
    assert capability_reasons(result, "H-PART") == ["capability_unknown"]
    assert excluded_reasons(result, "H-PART")[0]["capability_code"] == "mri"


# ---- progressive search ---------------------------------------------------------------------------
def test_search_expands_until_an_eligible_hospital_is_found(make_db, tmp_path):
    db = make_db([
        hospital("H-NEAR-UNK", 3, {"ct": ("unknown", [])}),
        hospital("H-MID", 20, {"ct": documented("EV-MID")}),
        hospital("H-FAR", 44, {"ct": documented("EV-FAR")}),
    ])
    result = run(make_service(db, FakeRouting(), tmp_path), request())
    assert result["search"]["radii_m_tried"] == [10_000.0, 25_000.0]
    assert result["search"]["final_radius_m"] == 25_000.0
    assert result["search"]["eligible_found"] is True
    assert result["search"]["reached_max_radius"] is False
    assert [c["hospital_id"] for c in result["candidates"]] == ["H-MID"]
    assert result["eligible_count"] == 1


def test_search_stops_at_first_step_and_ignores_hospitals_beyond_it(make_db, tmp_path):
    db = make_db([hospital("H-NEAR", 5, {"ct": documented("EV-N")}), hospital("H-FAR", 44, {"ct": documented("EV-F")})])
    result = run(make_service(db, FakeRouting(), tmp_path), request())
    assert result["search"]["radii_m_tried"] == [10_000.0]
    assert [c["hospital_id"] for c in result["candidates"]] == ["H-NEAR"]


def test_search_reaches_max_radius_and_says_so_when_nothing_is_eligible(make_db, tmp_path):
    db = make_db([hospital("H-UNK", 44, {"ct": ("unknown", [])})])
    result = run(make_service(db, FakeRouting(), tmp_path), request())
    assert result["search"]["radii_m_tried"] == [10_000.0, 25_000.0, 50_000.0]
    assert result["search"]["reached_max_radius"] is True
    assert result["search"]["eligible_found"] is False


# ---- no eligible candidate and no invented hospital -----------------------------------------------
def test_no_eligible_candidate_returns_professional_review_message_and_no_hospital(make_db, tmp_path):
    db = make_db([hospital("H-ABS", 5, {"ct": ("absent", ["EV-A"])})])
    result = run(make_service(db, FakeRouting(), tmp_path, approved=False), request())
    assert result["status"] == "no_eligible_candidate"
    assert result["review_message"] == NO_ELIGIBLE_MESSAGE
    assert result["primary"] is None and result["backups"] == [] and result["candidates"] == []


def test_empty_pool_is_no_eligible_candidate(make_db, tmp_path):
    db = make_db([])
    result = run(make_service(db, FakeRouting(), tmp_path), request())
    assert result["status"] == "no_eligible_candidate"
    assert result["primary"] is None


# ---- road ETA -------------------------------------------------------------------------------------
def test_routing_down_means_eta_unavailable_and_no_straight_line_value(make_db, tmp_path):
    db = make_db([hospital("H-A", 5, {"ct": documented("EV-A")}), hospital("H-B", 8, {"ct": documented("EV-B")})])
    routing = FakeRouting(error=RoutingUnavailable("OSRM is not reachable"))
    result = run(make_service(db, routing, tmp_path, approved=True, rules_path=write_approved_rules(tmp_path / "r.yaml")),
                 request())
    assert result["status"] == "routing_unavailable"
    assert result["primary"] is None
    assert len(result["candidates"]) == 2
    for candidate in result["candidates"]:
        assert candidate["route"] is None
        assert candidate["eta_status"] == "unavailable"
        assert any(w.startswith(ETA_UNAVAILABLE_ROUTING) for w in candidate["warnings"])
    # The circuit breaker stops further OSRM calls after the first service failure.
    assert routing.calls == ["H-A"]


def test_routing_down_without_approval_still_lists_candidates_with_unavailable_eta(make_db, tmp_path):
    db = make_db([hospital("H-A", 5, {"ct": documented("EV-A")})])
    routing = FakeRouting(error=RoutingUnavailable("OSRM returned HTTP 500"))
    result = run(make_service(db, routing, tmp_path), request())
    assert result["status"] == "professional_review_required"
    assert result["candidates"][0]["eta_status"] == "unavailable"
    assert result["candidates"][0]["route"] is None


def test_no_road_route_excludes_that_hospital_as_route_unavailable(make_db, tmp_path):
    db = make_db([hospital("H-NOROAD", 5, {"ct": documented("EV-1")}), hospital("H-OK", 6, {"ct": documented("EV-2")})])
    routing = FakeRouting(durations={"H-OK": 420}, errors_by_id={
        "H-NOROAD": RoutingUnavailable("no road route to H-NOROAD (NoRoute)")})
    result = run(make_service(db, routing, tmp_path), request())
    assert [c["hospital_id"] for c in result["candidates"]] == ["H-OK"]
    reasons = excluded_reasons(result, "H-NOROAD")
    assert reasons[0]["reason_code"] == "route_unavailable"
    assert reasons[0]["capability_code"] is None
    assert result["eligible_count"] == 1


def test_route_checks_are_limited_and_the_rest_are_listed_with_eta_unavailable(make_db, tmp_path):
    db = make_db([hospital(f"H-{i}", 5 + i, {"ct": documented(f"EV-{i}")}) for i in range(3)])
    config = ReferralConfig(radii_m=(10_000.0,), max_route_checks=1, max_ranked_candidates=20, max_exclusions_listed=200)
    routing = FakeRouting(durations={"H-0": 300})
    result = run(make_service(db, routing, tmp_path, config=config), request())
    assert routing.calls == ["H-0"]
    unrouted = [c for c in result["candidates"] if c["eta_status"] == "unavailable"]
    assert len(unrouted) == 2
    assert all(any(w == ETA_UNAVAILABLE_LIMIT for w in c["warnings"]) for c in unrouted)


def test_primary_and_at_most_two_backups_ordered_by_road_eta(make_db, tmp_path):
    db = make_db([hospital("H-A", 5, {"ct": documented("EV-A")}), hospital("H-B", 6, {"ct": documented("EV-B")}),
                  hospital("H-C", 7, {"ct": documented("EV-C")}), hospital("H-D", 8, {"ct": documented("EV-D")})])
    routing = FakeRouting(durations={"H-A": 500, "H-B": 100, "H-C": 200, "H-D": 300})
    rules = write_approved_rules(tmp_path / "approved.yaml")
    result = run(make_service(db, routing, tmp_path, approved=True, rules_path=rules), request())
    assert result["status"] == "candidates_found"
    assert result["primary"]["hospital_id"] == "H-B"
    assert [b["hospital_id"] for b in result["backups"]] == ["H-C", "H-D"]
    assert result["candidates"] == []  # the ranked list is decision-support output only
    assert result["clinical_rules"] == "approved"


def test_unapproved_mode_returns_ranked_candidates_and_no_primary(make_db, tmp_path):
    db = make_db([hospital("H-A", 5, {"ct": documented("EV-A")}), hospital("H-B", 6, {"ct": documented("EV-B")})])
    routing = FakeRouting(durations={"H-A": 500, "H-B": 100})
    result = run(make_service(db, routing, tmp_path), request())
    assert result["clinical_rules"] == "not_approved"
    assert result["primary"] is None and result["backups"] == []
    assert [c["hospital_id"] for c in result["candidates"]] == ["H-B", "H-A"]
    assert result["status"] == "professional_review_required"


# ---- clinical approval gate (fail closed) ----------------------------------------------------------
def test_approval_true_without_an_approved_rules_file_fails_closed(make_db, tmp_path):
    db = make_db([hospital("H-A", 5, {"ct": documented("EV-A")})])
    service = make_service(db, FakeRouting(), tmp_path, approved=True)
    with pytest.raises(ServiceNotConfigured) as caught:
        asyncio.run(service.evaluate(request()))
    assert "no approved referral rules file" in caught.value.message
    assert caught.value.details == {"dependency": "approved referral rules"}


@pytest.mark.parametrize("kwargs", [
    {"status": "draft"},
    {"rules_version": "9.9-other"},
    {"rule": "stabilise_first"},
])
def test_approval_true_with_an_invalid_rules_file_fails_closed(make_db, tmp_path, kwargs):
    db = make_db([hospital("H-A", 5, {"ct": documented("EV-A")})])
    rules = write_approved_rules(tmp_path / "bad.yaml", **kwargs)
    service = make_service(db, FakeRouting(), tmp_path, approved=True, rules_path=rules)
    with pytest.raises(ServiceNotConfigured):
        asyncio.run(service.evaluate(request()))


def test_default_settings_keep_the_clinical_gate_closed():
    from api.v2.config import load_settings

    assert load_settings({"SERVICE_MODE": "mock"}).clinical_rules_approved is False
    assert load_settings({"SERVICE_MODE": "mock", "CLINICAL_RULES_APPROVED": "true"}).clinical_rules_approved is True


def test_clinical_gate_does_not_read_a_file_when_approval_is_off(tmp_path):
    gate = ClinicalGate(approval_requested=False, rules_version=RULES, approved_rules_path=tmp_path / "absent.yaml")
    assert gate.resolve() == "not_approved"


# ---- requirements are explicit, never inferred ----------------------------------------------------
def test_care_requirements_are_not_inferred_from_patient_observations(make_db, tmp_path):
    db = make_db([hospital("H-EMERG", 5, {"emergency_department": documented("EV-E"), "ct": documented("EV-C")})])
    observations = [{"observation_id": "O1", "code": "breathing_difficulty", "value": True,
                     "status": "confirmed", "source": "voice", "observed_at": TS}]
    result = run(make_service(db, FakeRouting(), tmp_path),
                 request(codes=None, observations=observations))
    assert result["status"] == "insufficient_information"
    assert result["care_requirements"] is None
    assert result["candidates"] == [] and result["exclusions"] == [] and result["search"] is None


def test_observations_do_not_add_requirements_to_the_selected_codes(make_db, tmp_path):
    db = make_db([hospital("H-MRI-ONLY", 5, {"mri": documented("EV-M")})])
    observations = [{"observation_id": "O1", "code": "breathing_difficulty", "value": True,
                     "status": "confirmed", "source": "voice", "observed_at": TS}]
    result = run(make_service(db, FakeRouting(), tmp_path),
                 request(codes=["mri"], observations=observations))
    assert result["care_requirements"] == {"codes": ["mri"], "requirements_source": "user_selected"}
    assert result["candidates"][0]["matched_capabilities"] == ["mri"]
    assert "emergency_department" not in str(result)


def test_codes_outside_the_vocabulary_are_rejected(make_db, tmp_path):
    db = make_db([hospital("H-A", 5, {"ct": documented("EV-A")})])
    with pytest.raises(InvalidRequest):
        asyncio.run(make_service(db, FakeRouting(), tmp_path).evaluate(request(codes=["not_a_code"])))


def test_version_mismatches_are_rejected(make_db, tmp_path):
    db = make_db([hospital("H-A", 5, {"ct": documented("EV-A")})])
    service = make_service(db, FakeRouting(), tmp_path)
    with pytest.raises(DatasetVersionMismatch):
        asyncio.run(service.evaluate(request(dataset_version="demo-002")))
    with pytest.raises(RulesVersionMismatch):
        asyncio.run(service.evaluate(request(rules_version="9.9")))


def test_client_supplied_profile_fields_are_rejected(make_db, tmp_path):
    db = make_db([hospital("H-A", 5, {"ct": documented("EV-A")})])
    with pytest.raises(InvalidRequest):
        asyncio.run(make_service(db, FakeRouting(), tmp_path).evaluate(request(required_capabilities=["ct"])))


# ---- configuration --------------------------------------------------------------------------------
def test_shipped_referral_config_is_valid_and_ascending():
    config = load_referral_config()
    assert list(config.radii_m) == sorted(set(config.radii_m))
    assert 0 < config.radii_m[-1] <= 500_000
    assert load_rules_version() == RULES


def test_malformed_radius_steps_fail_at_startup(tmp_path):
    path = tmp_path / "referral.yaml"
    path.write_text("search:\n  radii_m: [50000, 10000]\n  max_route_checks: 1\n"
                    "  max_ranked_candidates: 1\n  max_exclusions_listed: 1\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_referral_config(path)


def test_referral_config_file_lists_the_mechanics_only():
    text = (REPO_ROOT / "config" / "v2" / "referral.yaml").read_text(encoding="utf-8")
    assert "NOT CLINICAL" in text and "CLINICAL_RULES_APPROVED" in text
