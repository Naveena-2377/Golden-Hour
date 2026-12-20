"""M2-01 foundation tests: config, models, error envelope, health, CORS, OpenAPI consistency."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from api.main import app as main_app
from api.v2 import install
from api.v2.config import ConfigError, V2Settings, load_settings
from api.v2.dependencies import get_assessment_service, get_hospital_repository
from api.v2.errors import ServiceNotConfigured
from api.v2.models import (
    ApiError,
    AssessmentRequest,
    DatasetManifest,
    HealthResponse,
    Hospital,
    NavigationRoute,
    NearbyRequest,
    NearbyResponse,
    Observation,
    ReferralRequest,
    ReferralResult,
)
from core_v2.errors import HospitalNotFound

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "contracts" / "v2" / "fixtures"
CONTRACT = ROOT / "contracts" / "v2" / "openapi.yaml"
DOMAIN = ROOT / "contracts" / "v2" / "domain.schema.json"

INCIDENT = "3f2a9c1e-7b4d-4e8a-9c2f-1a5b6c7d8e90"
TS = "2026-12-19T10:00:00Z"


def _app(settings: V2Settings | None = None) -> FastAPI:
    """Fresh app with v2 installed and test-only routes. Test routes never reach the OpenAPI checks."""
    fresh = FastAPI()
    install(fresh, settings or V2Settings())

    @fresh.post("/v2/_test/referral")
    def echo_referral(body: ReferralRequest) -> dict:
        return {"ok": True}

    @fresh.get("/v2/_test/boom")
    def boom() -> dict:
        raise RuntimeError("internal secret detail")

    @fresh.get("/v2/_test/core")
    def core_error() -> dict:
        raise HospitalNotFound("internal detail SYN-X")

    @fresh.get("/v2/_test/repo")
    def needs_repo(repo=Depends(get_hospital_repository)) -> dict:  # noqa: B008
        return {"ok": True}

    return fresh


def _referral_body(**extra) -> dict:
    body = {
        "incident_id": INCIDENT,
        "incident_revision": 3,
        "patient": {"patient_id": "P1", "age_group": "adult", "observations": []},
        "origin": {"lat": 13.0, "lon": 80.2, "accuracy_m": 12.5, "heading_deg": None,
                   "captured_at": TS, "source": "gps"},
        "dataset_version": "statewide-001",
        "rules_version": "2.0-draft-001",
    }
    body.update(extra)
    return body


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


# ---- app boot, health, v1 ------------------------------------------------------------------------
def test_app_boots_in_mock_mode_and_health_reports_mock_states():
    response = TestClient(main_app).get("/v2/health")
    assert response.status_code == 200
    body = HealthResponse.model_validate(response.json())
    assert body.status == "ok"
    assert body.api_version == "2.0"
    assert body.dataset_version == "statewide-001"
    assert body.services.model_dump() == {"database": "mock", "routing": "mock", "voice": "mock"}


def test_v1_health_is_unchanged():
    response = TestClient(main_app).get("/v1/health")
    assert response.status_code == 200
    assert set(response.json()) == {"status", "time"}
    assert response.json()["status"] == "ok"


def test_v1_unknown_route_keeps_v1_error_envelope():
    # api/errors_v1.py: v1 errors use the v1 envelope with code NOT_FOUND (v2 errors are unaffected).
    response = TestClient(main_app).get("/v1/does-not-exist")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_real_mode_reports_database_configured_and_never_ready(monkeypatch):
    monkeypatch.setenv("OSRM_URL", "http://osrm.test:5000")  # real mode refuses to start without it
    settings = V2Settings(service_mode="real", database_url="sqlite:///unused.db")
    body = TestClient(_app(settings)).get("/v2/health").json()
    # overlay is reported in real mode. It is not_configured here because HOSPITAL_OVERLAY_PATH is unset.
    assert body["services"] == {"database": "configured", "routing": "not_configured", "voice": "not_configured",
                                "overlay": "not_configured"}
    assert body["dataset_version"] is None
    assert body["status"] == "degraded"
    assert "ready" not in body["services"].values()


def test_real_mode_dependency_returns_503_not_configured_envelope(monkeypatch):
    monkeypatch.setenv("OSRM_URL", "http://osrm.test:5000")
    settings = V2Settings(service_mode="real", database_url="sqlite:///unused.db")
    fresh = _app(settings)

    @fresh.get("/v2/_test/assessment")
    def needs_assessment(svc=Depends(get_assessment_service)) -> dict:  # noqa: B008
        return {"ok": True}

    response = TestClient(fresh).get("/v2/_test/assessment")
    assert response.status_code == 503
    error = ApiError.model_validate(response.json())
    assert error.error.code == "PROVIDER_UNAVAILABLE"
    assert "not_configured" in error.error.message
    assert error.error.retryable is False


def test_dependency_override_swaps_repository_without_touching_routes(monkeypatch):
    monkeypatch.setenv("OSRM_URL", "http://osrm.test:5000")
    settings = V2Settings(service_mode="real", database_url="sqlite:///unused.db")
    fresh = _app(settings)
    sentinel = object()
    fresh.dependency_overrides[get_hospital_repository] = lambda: sentinel
    response = TestClient(fresh).get("/v2/_test/repo")
    assert response.status_code == 200


# ---- config --------------------------------------------------------------------------------------
def test_config_defaults_to_real_mode_with_local_release_database(tmp_path):
    release = tmp_path / "statewide-001"
    release.mkdir()
    (release / "tamil_nadu_hospitals.db").write_bytes(b"")
    settings = load_settings({"DATASET_DIR": str(tmp_path)})
    assert settings.service_mode == "real"
    assert settings.demo_mode is True
    assert settings.dataset_version == "statewide-001"
    assert settings.cors_origins == ("http://localhost:5173",)
    assert settings.voice_max_session_seconds == 300


def test_default_database_is_the_release_file_when_present(tmp_path):
    release = tmp_path / "statewide-001"
    release.mkdir()
    (release / "tamil_nadu_hospitals.db").write_bytes(b"")
    settings = load_settings({"DATASET_DIR": str(tmp_path)})
    assert settings.database_url == f"sqlite:///{(release / 'tamil_nadu_hospitals.db').as_posix()}"


def test_explicit_blank_database_url_overrides_the_default(tmp_path):
    release = tmp_path / "statewide-001"
    release.mkdir()
    (release / "tamil_nadu_hospitals.db").write_bytes(b"")
    with pytest.raises(ConfigError, match="DATABASE_URL"):
        load_settings({"DATASET_DIR": str(tmp_path), "DATABASE_URL": "  "})


def test_real_mode_without_database_url_fails_fast(tmp_path):
    with pytest.raises(ConfigError, match="DATABASE_URL"):
        load_settings({"SERVICE_MODE": "real", "DATASET_DIR": str(tmp_path)})
    with pytest.raises(ConfigError, match="DATABASE_URL"):
        install(FastAPI(), load_settings({"SERVICE_MODE": "real", "DATABASE_URL": "  "}))


def test_invalid_config_values_are_rejected():
    with pytest.raises(ConfigError):
        load_settings({"SERVICE_MODE": "staging"})
    with pytest.raises(ConfigError):
        load_settings({"DEMO_MODE": "maybe"})
    with pytest.raises(ConfigError):
        load_settings({"VOICE_MAX_SESSION_SECONDS": "0"})


# ---- models: fixtures, limits, strictness --------------------------------------------------------
@pytest.mark.parametrize(
    ("fixture", "model"),
    [
        ("health.synthetic.json", HealthResponse),
        ("referral_result.synthetic.json", ReferralResult),
        ("nearby_response.synthetic.json", NearbyResponse),
        ("navigation_route.synthetic.json", NavigationRoute),
        ("dataset_manifest.synthetic.json", DatasetManifest),
    ],
)
def test_valid_fixture_parses_and_round_trips(fixture, model):
    raw = _fixture(fixture)
    assert model.model_validate(raw).model_dump(mode="json") == raw


def test_referral_request_accepts_valid_body_and_rejects_care_requirements():
    assert ReferralRequest.model_validate(_referral_body()).dataset_version == "statewide-001"
    with pytest.raises(ValidationError):
        ReferralRequest.model_validate(_referral_body(required_capabilities=["ct"]))


def test_destination_authorized_true_is_rejected():
    raw = _fixture("referral_result.synthetic.json")
    raw["destination_authorized"] = True
    with pytest.raises(ValidationError):
        ReferralResult.model_validate(raw)


def test_schema_bounds_are_enforced():
    base_obs = {"observation_id": "O1", "code": "consciousness", "value": "x", "status": "reported",
                "source": "voice", "observed_at": TS}
    with pytest.raises(ValidationError):  # text over 2000 characters
        Observation.model_validate({**base_obs, "value": "x" * 2001})
    with pytest.raises(ValidationError):  # observations max 100 per patient
        AssessmentRequest.model_validate({
            "incident_id": INCIDENT, "incident_revision": 0, "language": "en", "rules_version": "2.0-draft-001",
            "patient": {"patient_id": "P1", "age_group": "adult",
                        "observations": [{**base_obs, "observation_id": f"O{i}"} for i in range(101)]},
        })
    with pytest.raises(ValidationError):  # nearby limit max 50
        NearbyRequest.model_validate({"origin": {"lat": 13, "lon": 80}, "limit": 51, "dataset_version": "statewide-001"})
    NearbyRequest.model_validate({"origin": {"lat": 13, "lon": 80}, "limit": 50, "dataset_version": "statewide-001"})
    with pytest.raises(ValidationError):  # backups max 2
        raw = _fixture("referral_result.synthetic.json")
        raw["backups"] = [raw["backups"][0]] * 3
        ReferralResult.model_validate(raw)
    with pytest.raises(ValidationError):  # coordinates out of range
        Hospital.model_validate({**_fixture("nearby_response.synthetic.json")["hospitals"][0],
                                 "coordinates": {"lat": 95, "lon": 80}})
    with pytest.raises(ValidationError):  # naive timestamp has no offset
        Observation.model_validate({**base_obs, "observed_at": "2026-12-19T10:00:00"})


# ---- HTTP validation and error envelope ----------------------------------------------------------
def test_malformed_request_returns_422_envelope_without_internal_detail():
    body = _referral_body(incident_id="not-a-uuid-SECRET-VALUE")
    response = TestClient(_app()).post("/v2/_test/referral", json=body)
    assert response.status_code == 422
    assert "SECRET-VALUE" not in response.text
    error = ApiError.model_validate(response.json())
    assert error.error.code == "INVALID_REQUEST"
    assert error.error.retryable is False
    assert error.error.details["fields"][0]["field"] == "body.incident_id"


def test_extra_field_in_referral_request_is_rejected_over_http():
    body = _referral_body(required_capabilities=["ct"])
    response = TestClient(_app()).post("/v2/_test/referral", json=body)
    assert response.status_code == 422
    fields = response.json()["error"]["details"]["fields"]
    assert {"field": "body.required_capabilities", "problem": "extra_forbidden"} in fields


def test_v1_validation_shape_is_not_replaced_by_v2_envelope():
    fresh = _app()

    @fresh.post("/v1/_test/echo")
    def v1_echo(body: NearbyRequest) -> dict:
        return {"ok": True}

    response = TestClient(fresh).post("/v1/_test/echo", json={"limit": 0})
    assert response.status_code == 422
    assert "detail" in response.json()
    assert "error" not in response.json()


def test_error_envelope_has_no_traceback_or_internal_message():
    client = TestClient(_app(), raise_server_exceptions=False)
    response = client.get("/v2/_test/boom")
    assert response.status_code == 500
    text = response.text
    for forbidden in ("Traceback", "RuntimeError", "internal secret detail", "File \""):
        assert forbidden not in text
    error = ApiError.model_validate(response.json())
    assert error.error.code == "INTERNAL_ERROR"


def test_core_error_maps_to_status_and_hides_message_outside_demo_mode():
    demo = TestClient(_app(V2Settings(demo_mode=True))).get("/v2/_test/core")
    assert demo.status_code == 404
    assert demo.json()["error"]["code"] == "HOSPITAL_NOT_FOUND"
    assert demo.json()["error"]["message"] == "internal detail SYN-X"

    prod = TestClient(_app(V2Settings(demo_mode=False))).get("/v2/_test/core")
    assert prod.status_code == 404
    assert "internal detail" not in prod.text
    assert prod.json()["error"]["details"] == {}


def test_service_not_configured_is_a_503_error_type():
    assert ServiceNotConfigured("x").code == "PROVIDER_UNAVAILABLE"


# ---- CORS ----------------------------------------------------------------------------------------
def test_cors_allows_only_configured_origin_on_v2():
    client = TestClient(_app(V2Settings(cors_origins=("http://localhost:5173",))))
    allowed = client.get("/v2/health", headers={"Origin": "http://localhost:5173"})
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:5173"
    for origin in ("https://evil.example", "http://localhost:5174"):
        denied = client.get("/v2/health", headers={"Origin": origin})
        assert "access-control-allow-origin" not in denied.headers
    preflight = client.options("/v2/health", headers={
        "Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in preflight.headers


def test_main_app_v2_cors_does_not_allow_unknown_origin():
    response = TestClient(main_app).get("/v2/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in response.headers


# ---- OpenAPI consistency with contracts/v2/openapi.yaml ------------------------------------------
def test_generated_v2_openapi_is_a_subset_of_the_contract():
    contract = yaml.safe_load(CONTRACT.read_text(encoding="utf-8"))
    generated = install_free_app().openapi()

    v2_paths = [p for p in generated["paths"] if p.startswith("/v2")]
    assert v2_paths, "no /v2 paths generated"
    assert set(v2_paths) <= set(contract["paths"])

    health = generated["paths"]["/v2/health"]["get"]
    assert health["operationId"] == contract["paths"]["/v2/health"]["get"]["operationId"] == "getHealth"
    ref = health["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    assert ref.endswith("/HealthResponse")
    assert "503" in health["responses"]

    domain = json.loads(DOMAIN.read_text(encoding="utf-8"))["$defs"]["healthResponse"]
    generated_health = generated["components"]["schemas"]["HealthResponse"]
    assert sorted(generated_health["required"]) == sorted(domain["required"])
    services_ref = generated_health["properties"]["services"]["$ref"].rsplit("/", 1)[-1]
    generated_services = generated["components"]["schemas"][services_ref]
    assert sorted(generated_services["required"]) == sorted(domain["properties"]["services"]["required"])


def install_free_app() -> FastAPI:
    """App with v2 installed and no test-only routes."""
    fresh = FastAPI()
    install(fresh, V2Settings())
    return fresh
