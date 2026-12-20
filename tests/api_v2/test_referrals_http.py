"""POST /v2/referrals/evaluate in real mode: contract, error states and dependency wiring. Owner: M2 (WS2).

Responses are validated against contracts/v2/domain.schema.json (referralResult). The engine is covered in
test_referrals_engine.py. Here: the route, the envelope, the real-mode wiring from SERVICE_MODE=real, and the
explicit not_configured states. Routing is faked with an override, except in the wiring test that points OSRM
at a closed local port.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from api.v2 import install
from api.v2.config import V2Settings, load_settings
from api.v2.dependencies import get_referral_service
from api.v2.referral_engine import ClinicalGate, load_capability_codes
from core_v2.errors import RoutingUnavailable
from referral_builder import DATASET, ORIGIN_LAT, ORIGIN_LON, RULES, TS, build_release
from test_referrals_engine import TEST_CONFIG, FakeRouting, documented, hospital, make_service

ROOT = Path(__file__).resolve().parents[2]
DOMAIN = json.loads((ROOT / "contracts" / "v2" / "domain.schema.json").read_text(encoding="utf-8"))
INCIDENT = "3f2a9c1e-7b4d-4e8a-9c2f-1a5b6c7d8e90"
ORIGIN = {"lat": ORIGIN_LAT, "lon": ORIGIN_LON, "accuracy_m": 12.5, "heading_deg": None,
          "captured_at": TS, "source": "gps"}


def assert_contract(name: str, body: dict) -> None:
    schema = {"$defs": DOMAIN["$defs"], "$ref": f"#/$defs/{name}"}
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(body)


def body(codes=("ct",), **overrides) -> dict:
    payload = {
        "incident_id": INCIDENT,
        "incident_revision": 3,
        "patient": {"patient_id": "P1", "age_group": "adult", "observations": []},
        "origin": ORIGIN,
        "dataset_version": DATASET,
        "rules_version": RULES,
    }
    if codes is not None:
        payload["care_requirements"] = {"codes": list(codes), "requirements_source": "user_selected"}
    payload.update(overrides)
    return payload


def app_with_service(service) -> FastAPI:
    app = FastAPI()
    install(app, V2Settings())  # mock mode for the rest of the app; the referral dependency is overridden
    app.dependency_overrides[get_referral_service] = lambda: service
    return app


@pytest.fixture
def release(tmp_path) -> Path:
    return build_release(tmp_path / "release.db", [
        hospital("H-NEAR", 5, {"ct": documented("EV-NEAR")}),
        hospital("H-UNK", 7, {"ct": ("unknown", [])}),
    ])


def test_candidates_are_returned_in_contract_shape_without_a_primary(release, tmp_path):
    routing = FakeRouting(durations={"H-NEAR": 300})
    client = TestClient(app_with_service(make_service(release, routing, tmp_path)))
    response = client.post("/v2/referrals/evaluate", json=body())
    assert response.status_code == 200, response.text
    result = response.json()
    assert_contract("referralResult", result)
    assert result["clinical_rules"] == "not_approved"
    assert result["primary"] is None and result["backups"] == []
    assert result["status"] == "professional_review_required"
    assert [c["hospital_id"] for c in result["candidates"]] == ["H-NEAR"]
    assert result["candidates"][0]["route"]["engine"] == "osrm"
    assert [e["hospital_id"] for e in result["exclusions"]] == ["H-UNK"]
    assert result["exclusions"][0]["reasons"][0]["reason_code"] == "capability_unknown"
    assert result["destination_authorized"] is False


def test_routing_down_is_contract_valid_with_null_route(release, tmp_path):
    routing = FakeRouting(error=RoutingUnavailable("OSRM is not reachable"))
    client = TestClient(app_with_service(make_service(release, routing, tmp_path)))
    result = client.post("/v2/referrals/evaluate", json=body()).json()
    assert_contract("referralResult", result)
    candidate = result["candidates"][0]
    assert candidate["route"] is None and candidate["eta_status"] == "unavailable"


def test_no_care_requirements_is_insufficient_information_not_a_guess(release, tmp_path):
    client = TestClient(app_with_service(make_service(release, FakeRouting(), tmp_path)))
    response = client.post("/v2/referrals/evaluate", json=body(codes=None))
    assert response.status_code == 200
    result = response.json()
    assert_contract("referralResult", result)
    assert result["status"] == "insufficient_information"
    assert result.get("care_requirements") is None  # omitted when not provided


def test_no_eligible_candidate_is_a_200_result(release, tmp_path):
    client = TestClient(app_with_service(make_service(release, FakeRouting(), tmp_path)))
    result = client.post("/v2/referrals/evaluate", json=body(codes=["mri"])).json()
    assert_contract("referralResult", result)
    assert result["status"] == "no_eligible_candidate"
    assert result["primary"] is None


@pytest.mark.parametrize("extra", [
    {"care_requirements": {"codes": ["ct"], "requirements_source": "inferred"}},
    {"care_requirements": {"codes": ["ct"], "requirements_source": "user_selected", "extra": 1}},
    {"care_requirements": {"codes": ["not_a_code"], "requirements_source": "user_selected"}},
])
def test_invalid_care_requirement_bodies_are_rejected_with_the_envelope(release, tmp_path, extra):
    client = TestClient(app_with_service(make_service(release, FakeRouting(), tmp_path)))
    payload = body(codes=None, **extra)
    response = client.post("/v2/referrals/evaluate", json=payload)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


def test_approval_requested_without_rules_file_is_an_explicit_503(release, tmp_path):
    service = make_service(release, FakeRouting(), tmp_path, approved=True)
    client = TestClient(app_with_service(service))
    response = client.post("/v2/referrals/evaluate", json=body())
    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "PROVIDER_UNAVAILABLE"
    assert error["details"]["state"] == "not_configured"
    assert "Traceback" not in response.text


def test_real_mode_without_routing_leaves_referral_not_configured(release):
    # Startup refuses real mode without OSRM_URL, so this only checks the wiring: no routing, no referral service.
    from api.v2.dependencies import build_services

    services = build_services(V2Settings(service_mode="real", database_url=f"sqlite:///{release.as_posix()}",
                                         osrm_url=None))
    assert services.referral is None
    app = FastAPI()
    install(app, V2Settings())
    app.state.v2_services = services
    response = TestClient(app).post("/v2/referrals/evaluate", json=body())
    assert response.status_code == 503
    assert response.json()["error"]["details"]["state"] == "not_configured"


def test_real_mode_wiring_uses_osrm_and_reports_unreachable_road_as_unavailable_eta(release, monkeypatch):
    # Port 9 on loopback is closed, so OSRM is unreachable. The engine must report ETA unavailable, not a distance.
    monkeypatch.setenv("OSRM_URL", "http://127.0.0.1:9")
    settings = V2Settings(service_mode="real", database_url=f"sqlite:///{release.as_posix()}",
                          osrm_url="http://127.0.0.1:9", dataset_version=DATASET)
    app = FastAPI()
    install(app, settings)
    response = TestClient(app).post("/v2/referrals/evaluate", json=body())
    assert response.status_code == 200, response.text
    result = response.json()
    assert_contract("referralResult", result)
    assert result["status"] == "professional_review_required"
    candidate = result["candidates"][0]
    assert candidate["route"] is None and candidate["eta_status"] == "unavailable"


def test_clinical_gate_defaults_to_not_approved_and_reads_no_file(tmp_path):
    gate = ClinicalGate(approval_requested=False, rules_version=RULES, approved_rules_path=tmp_path / "none.yaml")
    assert gate.resolve() == "not_approved"
    assert "ct" in load_capability_codes()
