"""Handover lists every referral candidate with its status (WS4 handover verification). Owner: M2.

Real referral engine (synthetic release database, fake road router, no network) feeding the real incident service.
Covers:
- clinical rules not approved: every ranked candidate is in the handover as ranked_not_approved, no primary is
  designated and the text says so;
- clinical rules approved with road estimates: primary and backups carry their statuses;
- after a correction, the text and the JSON facts carry the same digest and the same incident revision.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient
from referral_builder import DATASET, ORIGIN_LAT, ORIGIN_LON, RULES, TS, build_release

from api.v2 import install
from api.v2.config import V2Settings
from api.v2.incidents import IncidentService, IncidentStore
from api.v2.referral_engine import (
    ClinicalGate,
    RealReferralService,
    ReferralConfig,
    load_capability_codes,
)
from api.v2.repository import SqliteHospitalRepository
from core_v2.errors import RoutingUnavailable

PAIR = "P1"
OBS = "O1"
TEST_CONFIG = ReferralConfig(radii_m=(10_000.0, 25_000.0, 50_000.0), max_route_checks=15,
                             max_ranked_candidates=20, max_exclusions_listed=200)
CT_CARE = {"codes": ["ct"], "requirements_source": "user_selected"}
FOUR_HOSPITALS = [
    {"hospital_id": "H-1", "km": 2.0, "name": "Synthetic One", "caps": {"ct": ("documented", ["EV-CT"])}},
    {"hospital_id": "H-2", "km": 3.0, "name": "Synthetic Two", "caps": {"ct": ("documented", ["EV-CT"])}},
    {"hospital_id": "H-3", "km": 4.0, "name": "Synthetic Three", "caps": {"ct": ("documented", ["EV-CT"])}},
    {"hospital_id": "H-4", "km": 5.0, "name": "Synthetic Four", "caps": {"ct": ("documented", ["EV-CT"])}},
]


class Routing:
    """Deterministic road router with the same estimate() interface the engine uses. Never touches OSRM."""

    def __init__(self, durations: dict[str, float] | None = None) -> None:
        self.durations = durations or {}

    def estimate(self, origin, destination):
        seconds = float(self.durations.get(destination["hospital_id"], 600.0))
        return {"duration_s": seconds, "distance_m": seconds * 10, "calculated_at": TS,
                "estimated_arrival_at": TS, "engine": "osrm", "traffic_aware": False}


class IncidentRouting:
    def route(self, origin, destination):
        raise RoutingUnavailable("not used by the handover tests")


def _approved_rules(path: Path) -> Path:
    path.write_text(yaml.safe_dump({
        "approval": {"status": "approved", "reference": "synthetic test fixture"},
        "rules_version": RULES,
        "ranking": {"rule": "road_eta_then_distance"},
    }), encoding="utf-8")
    return path


def _referral_service(db: Path, tmp_path: Path, *, approved: bool, durations=None) -> RealReferralService:
    rules_path = _approved_rules(tmp_path / "approved-rules.yaml") if approved else tmp_path / "absent-rules.yaml"
    gate = ClinicalGate(approval_requested=approved, rules_version=RULES, approved_rules_path=rules_path)
    return RealReferralService(
        SqliteHospitalRepository(db), Routing(durations), dataset_version=DATASET, rules_version=RULES,
        gate=gate, config=TEST_CONFIG, capability_codes=load_capability_codes(), clock=lambda: TS,
    )


def _app(tmp_path: Path, service: RealReferralService) -> FastAPI:
    app = FastAPI()
    install(app, V2Settings(service_mode="mock", demo_mode=True, dataset_version=DATASET,
                            incident_db_path=str(tmp_path / "incidents.db")))
    services = app.state.v2_services
    services.routing = IncidentRouting()
    services.referral = service  # the real engine
    counter = iter(range(1, 10_000))
    app.state.v2_incidents = IncidentService(
        IncidentStore(tmp_path / "incidents.db"),
        services=services,
        dataset_version=DATASET,
        is_mock=True,
        clock=lambda: datetime(2026, 12, 19, 10, 0, 0, tzinfo=UTC),
        new_id=lambda: f"00000000-0000-4000-8000-{next(counter):012d}",
    )
    return app


def _create_incident(client: TestClient) -> str:
    body = {"dataset_version": DATASET, "rules_version": RULES, "contact_status": "with_patient",
            "language": "en", "reporter_contact": "+91 90000 00000",
            "original_location": {"source": "gps", "lat": ORIGIN_LAT, "lon": ORIGIN_LON, "accuracy_m": 10.0,
                                  "captured_at": TS}}
    response = client.post("/v2/incidents", json=body)
    assert response.status_code == 201, response.text
    return response.json()["incident_id"]


def _observation(value=True, expected=0, reason=None) -> dict:
    body = {"code": "breathing_difficulty", "value": value, "status": "confirmed", "source": "manual",
            "observed_at": TS, "expected_revision": expected}
    if reason is not None:
        body["reason"] = reason
    return body


def _run_referral(client: TestClient, iid: str) -> dict:
    assert client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PAIR, "age_group": "adult"}).status_code == 201
    assert client.put(f"/v2/incidents/{iid}/patients/{PAIR}/observations/{OBS}",
                      json=_observation()).status_code == 200
    response = client.post(f"/v2/incidents/{iid}/patients/{PAIR}/referral", json={"care_requirements": CT_CARE})
    assert response.status_code == 200, response.text
    return response.json()


def _referral_result(view: dict) -> dict:
    items = view["candidates"]["items"]
    assert len(items) == 1
    return items[0]["result"]


def assert_text_matches_facts(summary: dict) -> None:
    """The text is rendered from the same facts block: digest, revision and every value agree."""
    facts = summary["facts"]
    text = summary["text"]
    revision = summary["incident_revision"]
    assert facts["versions"]["incident_revision"] == revision
    assert {v["incident_revision"] for v in summary["views"].values()} == {revision}
    assert {v["summary_digest"] for v in summary["views"].values()} == {summary["summary_digest"]}
    assert f"digest {summary['summary_digest'][:16]}" in text
    assert f"revision {revision}" in text
    assert facts["candidate_designation"]["statement"] in text
    for cand in facts["candidates"]:
        assert f"Candidate [{cand['status']}]: {cand['name']}" in text
    for patient in facts["patients"]:
        for obs in patient["observations"]:
            value = "no value" if obs["value"] is None else obs["value"]
            assert f"{obs['code']}: {value} [{obs['marker']}] rev {obs['revision']}" in text


def test_not_approved_handover_lists_every_ranked_candidate_and_no_primary(tmp_path):
    db = build_release(tmp_path / "release.db", FOUR_HOSPITALS)
    client = TestClient(_app(tmp_path, _referral_service(db, tmp_path, approved=False)))
    iid = _create_incident(client)
    run = _run_referral(client, iid)
    result = _referral_result(run)
    assert result["clinical_rules"] == "not_approved"
    assert result["primary"] is None and result["backups"] == []

    summary = client.get(f"/v2/incidents/{iid}/handover").json()
    facts = summary["facts"]
    returned_ids = [c["hospital_id"] for c in result["candidates"]]
    assert len(returned_ids) == 4
    assert [c["hospital_id"] for c in facts["candidates"]] == returned_ids
    assert {c["status"] for c in facts["candidates"]} == {"ranked_not_approved"}
    assert "primary" not in {c["status"] for c in facts["candidates"]}
    assert facts["candidate_designation"]["primary_designated"] is False
    assert facts["candidate_designation"]["clinical_rules"] == "not_approved"
    assert "No primary designated: clinical rules are not approved" in facts["candidate_designation"]["statement"]
    assert facts["destination"] is None
    assert "No primary designated." in facts["uncertainties"]
    assert "Destination: none confirmed" in summary["text"]
    assert_text_matches_facts(summary)


def test_approved_handover_carries_primary_and_backup_statuses(tmp_path):
    db = build_release(tmp_path / "release.db", FOUR_HOSPITALS)
    durations = {"H-1": 900.0, "H-2": 300.0, "H-3": 600.0, "H-4": 1200.0}
    client = TestClient(_app(tmp_path, _referral_service(db, tmp_path, approved=True, durations=durations)))
    iid = _create_incident(client)
    result = _referral_result(_run_referral(client, iid))
    assert result["clinical_rules"] == "approved"
    assert result["primary"] is not None and len(result["backups"]) == 2

    summary = client.get(f"/v2/incidents/{iid}/handover").json()
    facts = summary["facts"]
    by_status = {}
    for cand in facts["candidates"]:
        by_status.setdefault(cand["status"], []).append(cand["hospital_id"])
    assert by_status["primary"] == [result["primary"]["hospital_id"]]
    assert by_status["backup"] == [b["hospital_id"] for b in result["backups"]]
    assert "ranked_not_approved" not in by_status
    assert facts["candidate_designation"]["primary_designated"] is True
    assert facts["candidate_designation"]["statement"] == (
        "Primary designated by the referral engine (clinical rules approved).")
    assert_text_matches_facts(summary)


def test_text_and_json_share_digest_and_revision_after_a_correction(tmp_path):
    db = build_release(tmp_path / "release.db", FOUR_HOSPITALS)
    client = TestClient(_app(tmp_path, _referral_service(db, tmp_path, approved=False)))
    iid = _create_incident(client)
    _run_referral(client, iid)
    before = client.get(f"/v2/incidents/{iid}/handover").json()
    assert_text_matches_facts(before)

    corrected = client.post(f"/v2/incidents/{iid}/patients/{PAIR}/observations/{OBS}/correct",
                            json=_observation(value=False, expected=1, reason="corrected by clinician"))
    assert corrected.status_code == 200, corrected.text
    after = client.get(f"/v2/incidents/{iid}/handover").json()
    assert after["incident_revision"] > before["incident_revision"]
    assert after["summary_digest"] != before["summary_digest"]
    assert_text_matches_facts(after)
    assert "breathing_difficulty: False [CONFIRMED] rev 2" in after["text"]
    assert [c["status"] for c in after["facts"]["candidates"]] == ["ranked_not_approved"] * 4
    assert "No primary designated" in after["text"]
