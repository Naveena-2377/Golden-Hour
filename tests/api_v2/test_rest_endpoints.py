"""M2-03 REST endpoint tests: all nine /v2 endpoints in mock mode, validation, error envelope, asset safety.

Responses are validated against the response $defs of contracts/v2/domain.schema.json. Mock services come
from core_v2 (synthetic data, placeholder rules). No clinical logic is asserted here.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from api.v2 import install
from api.v2.config import V2Settings
from api.v2.dependencies import get_assessment_service, get_navigation_service, get_referral_service
from core_v2.errors import (
    DatasetVersionMismatch,
    InvalidRequest,
    ProviderUnavailable,
    RequestTimeout,
    RulesVersionMismatch,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "contracts" / "v2" / "fixtures"
DOMAIN = json.loads((ROOT / "contracts" / "v2" / "domain.schema.json").read_text(encoding="utf-8"))

INCIDENT = "3f2a9c1e-7b4d-4e8a-9c2f-1a5b6c7d8e90"
TS = "2026-12-19T10:00:00Z"
RULES = "2.0-draft-001"
DATASET = "statewide-001"
UNREACHABLE = "SYN-H-E"  # core_v2 mock: no road route from any origin
CHENNAI = {"lat": 13.0827, "lon": 80.2707}
ORIGIN = {"lat": 13.0827, "lon": 80.2707, "accuracy_m": 12.5, "heading_deg": None,
          "captured_at": TS, "source": "gps"}
ENVELOPE_CODES = {
    "INVALID_REQUEST", "HOSPITAL_NOT_FOUND", "ASSET_NOT_FOUND", "DATASET_VERSION_MISMATCH",
    "RULES_VERSION_MISMATCH", "ROUTING_UNAVAILABLE", "PROVIDER_UNAVAILABLE", "REQUEST_TIMEOUT",
    "RATE_LIMITED", "INTERNAL_ERROR",
}
HOSPITAL_IDS = [s["hospital"]["hospital_id"] for s in json.loads(
    (FIXTURES / "scenarios.synthetic.json").read_text(encoding="utf-8"))["scenarios"]]
HEALTHY_HOSPITAL = next(h for h in HOSPITAL_IDS if h != UNREACHABLE)


# ---- helpers -----------------------------------------------------------------------------------
def assert_contract(name: str, body: dict) -> None:
    """Validate a body against one response $def of domain.schema.json."""
    schema = {"$defs": DOMAIN["$defs"], "$ref": f"#/$defs/{name}"}
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(body)


def assert_envelope(response, code: str, status: int, retryable: bool | None = None) -> None:
    assert response.status_code == status, response.text
    assert "Traceback" not in response.text
    body = response.json()
    assert_contract("apiError", body)
    assert body["error"]["code"] == code
    if retryable is not None:
        assert body["error"]["retryable"] is retryable


def make_app(settings: V2Settings | None = None, release_root: Path | None = None) -> FastAPI:
    app = FastAPI()
    install(app, settings or V2Settings())
    if release_root is not None:
        app.state.v2_release_root = release_root
    return app


@pytest.fixture
def client() -> TestClient:
    return TestClient(make_app())


def observation(value=True, status="confirmed", code="breathing_difficulty", obs_id="O1") -> dict:
    return {"observation_id": obs_id, "code": code, "value": value, "status": status,
            "source": "voice", "observed_at": TS}


def patient(observations: list[dict] | None = None) -> dict:
    return {"patient_id": "P1", "age_group": "adult", "observations": observations or []}


def referral_body(**overrides) -> dict:
    body = {
        "incident_id": INCIDENT,
        "incident_revision": 3,
        "patient": patient([observation()]),
        "origin": ORIGIN,
        "dataset_version": DATASET,
        "rules_version": RULES,
    }
    body.update(overrides)
    return body


def assessment_body(observations: list[dict] | None = None, **overrides) -> dict:
    body = {
        "incident_id": INCIDENT,
        "incident_revision": 3,
        "patient": patient(observations if observations is not None else [observation()]),
        "language": "en",
        "rules_version": RULES,
    }
    body.update(overrides)
    return body


def navigation_body(destination: str = HEALTHY_HOSPITAL, **overrides) -> dict:
    body = {
        "incident_id": INCIDENT,
        "origin": ORIGIN,
        "destination_hospital_id": destination,
        "dataset_version": DATASET,
    }
    body.update(overrides)
    return body


class _RaisesSync:
    """Stub for the sync services (assessment, guidance)."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    def evaluate(self, request):
        raise self.error

    def retrieve(self, request):
        raise self.error


class _RaisesAsync:
    """Stub for the async services (referral, navigation)."""

    def __init__(self, error: Exception) -> None:
        self.error = error

    async def evaluate(self, request):
        raise self.error

    async def get_route(self, request):
        raise self.error


# ---- system and dataset ------------------------------------------------------------------------
def test_health_matches_contract(client):
    response = client.get("/v2/health")
    assert response.status_code == 200
    assert_contract("healthResponse", response.json())
    assert response.json()["services"] == {"database": "mock", "routing": "mock", "voice": "mock"}


def test_dataset_manifest_matches_contract(client):
    response = client.get("/v2/dataset/manifest")
    assert response.status_code == 200
    body = response.json()
    assert_contract("datasetManifest", body)
    assert body["version"] == DATASET


def test_asset_404_when_release_folder_is_missing(tmp_path):
    client = TestClient(make_app(release_root=tmp_path / "none"))
    assert_envelope(client.get(f"/v2/assets/{DATASET}/asset.json"), "ASSET_NOT_FOUND", 404)


def test_asset_real_release_folder_serves_listed_file_only():
    """The statewide-001 release folder ships with the repo. A listed file is served; the manifest itself is not."""
    release = ROOT / "data" / "statewide" / "releases" / DATASET
    if not (release / "manifest.json").is_file():
        pytest.skip("statewide-001 release folder not present")
    client = TestClient(make_app())
    listed = client.get(f"/v2/assets/{DATASET}/data_quality_report.md")
    assert listed.status_code == 200
    assert listed.headers["content-type"].startswith("text/markdown")
    assert listed.headers["x-content-sha256"] == hashlib.sha256(listed.content).hexdigest()
    assert_envelope(client.get(f"/v2/assets/{DATASET}/manifest.json"), "ASSET_NOT_FOUND", 404)


# ---- asset serving: allowlist, content, integrity ----------------------------------------------
@pytest.fixture
def release(tmp_path):
    """A release folder with one listed JSON asset, one unlisted file and a secret outside the folder."""
    root = tmp_path / "releases"
    folder = root / DATASET
    folder.mkdir(parents=True)
    payload = b'{"hello": "asset"}'
    (folder / "asset.json").write_bytes(payload)
    (folder / "unlisted.json").write_bytes(b'{"unlisted": true}')
    (tmp_path / "secret.json").write_text("TOP-SECRET", encoding="utf-8")
    manifest = {
        "dataset_version": DATASET,
        "assets": [{"name": "asset.json", "bytes": len(payload),
                    "sha256": hashlib.sha256(payload).hexdigest()}],
    }
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return root


def test_asset_served_with_content_type_and_sha256(release):
    client = TestClient(make_app(release_root=release))
    response = client.get(f"/v2/assets/{DATASET}/asset.json")
    assert response.status_code == 200
    assert response.content == b'{"hello": "asset"}'
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["x-content-sha256"] == hashlib.sha256(response.content).hexdigest()
    assert "immutable" in response.headers["cache-control"]


def test_asset_not_in_manifest_is_404(release):
    client = TestClient(make_app(release_root=release))
    assert_envelope(client.get(f"/v2/assets/{DATASET}/unlisted.json"), "ASSET_NOT_FOUND", 404)


def test_asset_for_inactive_version_is_404(release):
    client = TestClient(make_app(release_root=release))
    assert_envelope(client.get("/v2/assets/demo-002/asset.json"), "ASSET_NOT_FOUND", 404)


def test_asset_with_wrong_bytes_is_not_served(release):
    (release / DATASET / "asset.json").write_bytes(b'{"hello": "TAMPER"}')  # same length, other content
    client = TestClient(make_app(release_root=release))
    assert_envelope(client.get(f"/v2/assets/{DATASET}/asset.json"), "ASSET_NOT_FOUND", 404)


def test_asset_without_manifest_is_404(release):
    (release / DATASET / "manifest.json").unlink()
    client = TestClient(make_app(release_root=release))
    assert_envelope(client.get(f"/v2/assets/{DATASET}/asset.json"), "ASSET_NOT_FOUND", 404)


TRAVERSAL_PATHS = [
    f"/v2/assets/{DATASET}/%2e%2e%2fsecret.json",
    f"/v2/assets/{DATASET}/..%2Fsecret.json",
    f"/v2/assets/{DATASET}/%2e%2e%5csecret.json",
    f"/v2/assets/{DATASET}/%2e%2e",
    f"/v2/assets/{DATASET}/%2Fetc%2Fpasswd",
    f"/v2/assets/{DATASET}/C%3A%5Cwindows%5Cwin.ini",
    f"/v2/assets/{DATASET}/.asset.json",
    "/v2/assets/..%2F..%2Fsecret/asset.json",
    "/v2/assets/%2e%2e/asset.json",
]


@pytest.mark.parametrize("path", TRAVERSAL_PATHS)
def test_asset_traversal_and_absolute_paths_are_rejected(release, path):
    client = TestClient(make_app(release_root=release))
    response = client.get(path)
    assert response.status_code in (400, 404), response.text
    assert "TOP-SECRET" not in response.text
    assert response.status_code != 200
    assert_contract("apiError", response.json())
    assert response.json()["error"]["code"] in {"INVALID_REQUEST", "ASSET_NOT_FOUND"}


def test_asset_invalid_path_returns_400_invalid_request(release):
    client = TestClient(make_app(release_root=release))
    assert_envelope(client.get(f"/v2/assets/{DATASET}/%2e%2e%2fsecret.json"), "INVALID_REQUEST", 400)


def test_asset_symlink_is_not_served(release):
    link = release / DATASET / "link.json"
    try:
        os.symlink(release.parent / "secret.json", link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted on this platform")
    manifest_path = release / DATASET / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["assets"].append({"name": "link.json", "bytes": 12, "sha256": "0" * 64})
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    client = TestClient(make_app(release_root=release))
    response = client.get(f"/v2/assets/{DATASET}/link.json")
    assert_envelope(response, "ASSET_NOT_FOUND", 404)
    assert "TOP-SECRET" not in response.text


# ---- hospitals -----------------------------------------------------------------------------------
def test_nearby_matches_contract_and_limit(client):
    response = client.post("/v2/hospitals/nearby", json={"origin": CHENNAI, "limit": 3, "dataset_version": DATASET})
    assert response.status_code == 200
    body = response.json()
    assert_contract("nearbyResponse", body)
    assert len(body["hospitals"]) <= 3


def test_nearby_limit_over_50_is_422(client):
    response = client.post("/v2/hospitals/nearby", json={"origin": CHENNAI, "limit": 51, "dataset_version": DATASET})
    assert_envelope(response, "INVALID_REQUEST", 422)


def test_nearby_dataset_version_mismatch_is_409(client):
    response = client.post("/v2/hospitals/nearby", json={"origin": CHENNAI, "limit": 3, "dataset_version": "demo-002"})
    assert_envelope(response, "DATASET_VERSION_MISMATCH", 409)


def test_hospital_detail_matches_contract(client):
    response = client.get(f"/v2/hospitals/{HEALTHY_HOSPITAL}")
    assert response.status_code == 200
    assert_contract("hospitalDetailsResponse", response.json())


def test_hospital_detail_with_dataset_version(client):
    assert client.get(f"/v2/hospitals/{HEALTHY_HOSPITAL}?dataset_version={DATASET}").status_code == 200
    assert_envelope(client.get(f"/v2/hospitals/{HEALTHY_HOSPITAL}?dataset_version=demo-002"), "DATASET_VERSION_MISMATCH", 409)


def test_missing_hospital_is_404(client):
    assert_envelope(client.get("/v2/hospitals/SYN-H-MISSING"), "HOSPITAL_NOT_FOUND", 404)


def test_malformed_hospital_id_is_422(client):
    assert_envelope(client.get("/v2/hospitals/bad%20id!"), "INVALID_REQUEST", 422)


# ---- assessment ----------------------------------------------------------------------------------
def test_assessment_with_answer_matches_contract(client):
    response = client.post("/v2/assessment", json=assessment_body())
    assert response.status_code == 200
    body = response.json()
    assert_contract("assessmentResponse", body)
    assert body["care_profile"]["assessment_status"] == "complete"


def test_assessment_unanswered_returns_next_question(client):
    response = client.post("/v2/assessment", json=assessment_body(observations=[]))
    assert response.status_code == 200
    body = response.json()
    assert_contract("assessmentResponse", body)
    assert body["care_profile"]["assessment_status"] == "insufficient_information"
    assert body["next_question_id"] is not None
    assert body["care_profile"]["urgency"] == "unknown"


def test_assessment_rules_version_mismatch_is_409(client):
    assert_envelope(client.post("/v2/assessment", json=assessment_body(rules_version="9.9")), "RULES_VERSION_MISMATCH", 409)


# ---- referrals -----------------------------------------------------------------------------------
def test_referral_candidates_match_contract_and_never_authorise(client):
    response = client.post("/v2/referrals/evaluate", json=referral_body())
    assert response.status_code == 200
    body = response.json()
    assert_contract("referralResult", body)
    assert body["destination_authorized"] is False
    assert len(body["backups"]) <= 2
    assert body["status"] in {"candidates_found", "no_eligible_candidate", "routing_unavailable"}


def test_referral_no_candidate_is_200_result(client):
    far_away = referral_body(origin={**ORIGIN, "lat": 0.0, "lon": 0.0})
    response = client.post("/v2/referrals/evaluate", json=far_away)
    assert response.status_code == 200
    body = response.json()
    assert_contract("referralResult", body)
    assert body["status"] == "no_eligible_candidate"
    assert body["primary"] is None
    assert body["backups"] == []
    assert body["destination_authorized"] is False


@pytest.mark.parametrize("field", ["required_capabilities", "preferred_capabilities"])
def test_client_supplied_care_requirements_are_rejected(client, field):
    response = client.post("/v2/referrals/evaluate", json=referral_body(**{field: ["ct"]}))
    assert_envelope(response, "INVALID_REQUEST", 422)


def test_referral_dataset_and_rules_mismatch_are_409(client):
    assert_envelope(client.post("/v2/referrals/evaluate", json=referral_body(dataset_version="demo-002")),
                    "DATASET_VERSION_MISMATCH", 409)
    assert_envelope(client.post("/v2/referrals/evaluate", json=referral_body(rules_version="9.9")),
                    "RULES_VERSION_MISMATCH", 409)


def test_referral_insufficient_information_is_200(client):
    response = client.post("/v2/referrals/evaluate", json=referral_body(patient=patient([])))
    assert response.status_code == 200
    assert_contract("referralResult", response.json())
    assert response.json()["status"] == "insufficient_information"


# ---- navigation ----------------------------------------------------------------------------------
def test_navigation_route_matches_contract_and_is_labelled_not_road(client):
    response = client.post("/v2/navigation/route", json=navigation_body())
    assert response.status_code == 200
    body = response.json()
    assert_contract("navigationRoute", body)
    assert body["estimate"]["engine"] == "mock"
    assert body["estimate"]["traffic_aware"] is False
    assert any("Not a road ETA" in w for w in body["warnings"])


def test_navigation_routing_unavailable_is_503_retryable(client):
    response = client.post("/v2/navigation/route", json=navigation_body(UNREACHABLE))
    assert_envelope(response, "ROUTING_UNAVAILABLE", 503, retryable=True)


def test_navigation_unknown_destination_is_404(client):
    assert_envelope(client.post("/v2/navigation/route", json=navigation_body("SYN-H-MISSING")), "HOSPITAL_NOT_FOUND", 404)


def test_navigation_dataset_mismatch_is_409(client):
    assert_envelope(client.post("/v2/navigation/route", json=navigation_body(dataset_version="demo-002")),
                    "DATASET_VERSION_MISMATCH", 409)


# ---- guidance ------------------------------------------------------------------------------------
GUIDANCE = {"guidance_ids": ["G-1", "G-2"], "language": "en", "rules_version": RULES}


def test_guidance_demo_returns_labelled_drafts(client):
    response = client.post("/v2/guidance", json=GUIDANCE)
    assert response.status_code == 200
    body = response.json()
    assert_contract("guidanceResponse", body)
    assert body["items"] and all(item["review_status"] == "draft" for item in body["items"])
    assert any("DRAFT" in w for w in body["warnings"])


def test_guidance_non_demo_returns_no_drafts_with_warning():
    client = TestClient(make_app(V2Settings(demo_mode=False)))
    response = client.post("/v2/guidance", json=GUIDANCE)
    assert response.status_code == 200
    body = response.json()
    assert_contract("guidanceResponse", body)
    assert body["items"] == []
    assert body["warnings"]


def test_guidance_rules_mismatch_is_409(client):
    assert_envelope(client.post("/v2/guidance", json={**GUIDANCE, "rules_version": "9.9"}), "RULES_VERSION_MISMATCH", 409)


# ---- validation: bounds and malformed bodies -----------------------------------------------------
def test_observations_over_100_per_patient_are_422(client):
    many = [observation(obs_id=f"O{i}") for i in range(101)]
    assert_envelope(client.post("/v2/assessment", json=assessment_body(observations=many)), "INVALID_REQUEST", 422)


def test_text_over_2000_characters_is_422(client):
    long_text = observation(value="x" * 2001, code="consciousness")
    assert_envelope(client.post("/v2/assessment", json=assessment_body(observations=[long_text])), "INVALID_REQUEST", 422)


def test_guidance_over_20_ids_is_422(client):
    ids = [f"G-{i}" for i in range(21)]
    assert_envelope(client.post("/v2/guidance", json={**GUIDANCE, "guidance_ids": ids}), "INVALID_REQUEST", 422)


def test_extra_fields_are_rejected(client):
    assert_envelope(client.post("/v2/assessment", json={**assessment_body(), "urgency": "red"}), "INVALID_REQUEST", 422)


@pytest.mark.parametrize("raw", ["{not json", "[]", "null"])
def test_malformed_body_is_422_envelope(client, raw):
    response = client.post("/v2/referrals/evaluate", content=raw, headers={"content-type": "application/json"})
    assert_envelope(response, "INVALID_REQUEST", 422)


def test_missing_body_is_422_envelope(client):
    assert_envelope(client.post("/v2/navigation/route"), "INVALID_REQUEST", 422)


# ---- error mapping -------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("error", "code", "status", "retryable"),
    [
        (InvalidRequest("bad"), "INVALID_REQUEST", 422, False),
        (DatasetVersionMismatch("bad"), "DATASET_VERSION_MISMATCH", 409, False),
        (RulesVersionMismatch("bad"), "RULES_VERSION_MISMATCH", 409, False),
        (ProviderUnavailable("bad"), "PROVIDER_UNAVAILABLE", 503, True),
        (RequestTimeout("bad"), "REQUEST_TIMEOUT", 504, True),
    ],
)
def test_core_errors_map_to_envelope(error, code, status, retryable):
    app = make_app()
    app.dependency_overrides[get_referral_service] = lambda: _RaisesAsync(error)
    app.dependency_overrides[get_navigation_service] = lambda: _RaisesAsync(error)
    app.dependency_overrides[get_assessment_service] = lambda: _RaisesSync(error)
    client = TestClient(app)
    assert_envelope(client.post("/v2/referrals/evaluate", json=referral_body()), code, status, retryable)
    assert_envelope(client.post("/v2/navigation/route", json=navigation_body()), code, status, retryable)
    assert_envelope(client.post("/v2/assessment", json=assessment_body()), code, status, retryable)


def test_unexpected_exception_returns_generic_envelope():
    class Broken:
        async def evaluate(self, request):
            raise RuntimeError("internal SECRET-DETAIL")

    app = make_app()
    app.dependency_overrides[get_referral_service] = lambda: Broken()
    response = TestClient(app, raise_server_exceptions=False).post("/v2/referrals/evaluate", json=referral_body())
    assert_envelope(response, "INTERNAL_ERROR", 500, retryable=False)
    assert "SECRET-DETAIL" not in response.text


def test_real_mode_without_services_returns_503_envelope(monkeypatch):
    monkeypatch.setenv("OSRM_URL", "http://osrm.test:5000")
    client = TestClient(make_app(V2Settings(service_mode="real", database_url="sqlite:///unused.db")))
    # Real mode wires only the hospital repository. Assessment is not wired, so it returns 503.
    body = {"incident_id": INCIDENT, "incident_revision": 3, "language": "en", "rules_version": RULES,
            "patient": {"patient_id": "P1", "age_group": "adult", "observations": []}}
    response = client.post("/v2/assessment", json=body)
    assert_envelope(response, "PROVIDER_UNAVAILABLE", 503, retryable=False)
