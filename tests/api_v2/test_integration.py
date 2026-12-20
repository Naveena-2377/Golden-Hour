"""M2-06 integration tests: the /v2 app as api.main installs it. Owner: M2.

Covers: mock boot with no keys, every REST endpoint once, one mock voice turn over the WebSocket, health without
secret values, REST and WebSocket rate limits, the dataset manifest adapter, and the import-then-serve flow on the
real statewide-001 release (skipped when the release folder is absent).

Run:  PYTHONPATH=. pytest tests/api_v2/test_integration.py -q -p no:cacheprovider
"""
from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker
from test_voice_gateway import _Finished, _GracefulClient  # shared WebSocket teardown harness

from api.main import app as main_app
from api.v2 import install
from api.v2.config import V2Settings, load_settings
from api.v2.models import ApiError, DatasetManifest
from api.v2.release_manifest import (
    ReleaseManifestError,
    load_release_manifest,
    to_dataset_manifest,
)
from api.v2.security import KeyedRateLimiter
from api.v2.voice_gateway import is_valid_event

ROOT = Path(__file__).resolve().parents[2]
DOMAIN = json.loads((ROOT / "contracts" / "v2" / "domain.schema.json").read_text(encoding="utf-8"))
FIXTURES = ROOT / "contracts" / "v2" / "fixtures"
RELEASES = ROOT / "data" / "statewide" / "releases"
RELEASE = RELEASES / "statewide-001"
RELEASE_READY = (RELEASE / "manifest.json").is_file()
SCRIPT = ROOT / "scripts" / "v2" / "import_release.py"

INCIDENT = json.loads((FIXTURES / "incident.synthetic.json").read_text(encoding="utf-8"))
INCIDENT_ID = INCIDENT["incident_id"]
REVISION = INCIDENT["revision"]
TS = "2026-12-19T10:00:00Z"
RULES = "2.0-draft-001"
DATASET = "statewide-001"
CHENNAI = {"lat": 13.0827, "lon": 80.2707}
ORIGIN = {"lat": 13.0827, "lon": 80.2707, "accuracy_m": 12.5, "heading_deg": None,
          "captured_at": TS, "source": "gps"}
SECRET_KEY = "sk-ant-TESTONLY-0123456789abcdef"
SECRET_SARVAM = "sarvam-TESTONLY-0123456789abcdef"
MOCK_ENV_KEYS = ("SERVICE_MODE", "DATABASE_URL", "OSRM_URL", "ENABLE_REAL_LLM", "ENABLE_REAL_VOICE",
                 "ANTHROPIC_API_KEY", "SARVAM_API_KEY", "DATASET_DIR", "DATASET_VERSION", "DEMO_MODE",
                 "ALLOW_UNSAFE_DEMO_WITH_REAL", "CORS_ORIGINS", "RATE_LIMIT_REST_BURST",
                 "RATE_LIMIT_REST_PER_MINUTE", "RATE_LIMIT_WS_BURST", "RATE_LIMIT_WS_PER_SECOND")


# ---- helpers ------------------------------------------------------------------------------------

def assert_contract(name: str, body: dict) -> None:
    schema = {"$defs": DOMAIN["$defs"], "$ref": f"#/$defs/{name}"}
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(body)


def assert_envelope(response, code: str, status: int, retryable: bool | None = None) -> None:
    assert response.status_code == status, response.text
    assert "Traceback" not in response.text
    body = response.json()
    ApiError.model_validate(body)
    assert body["error"]["code"] == code
    if retryable is not None:
        assert body["error"]["retryable"] is retryable


def clean_env(monkeypatch) -> None:
    for name in MOCK_ENV_KEYS:
        monkeypatch.delenv(name, raising=False)


def observation(value=True, status="confirmed") -> dict:
    return {"observation_id": "O1", "code": "breathing_difficulty", "value": value, "status": status,
            "source": "voice", "observed_at": TS}


def patient(observations: list[dict] | None = None) -> dict:
    return {"patient_id": "P1", "age_group": "adult", "observations": observations or []}


def assessment_body() -> dict:
    return {"incident_id": INCIDENT_ID, "incident_revision": REVISION, "patient": patient([observation()]),
            "language": "en", "rules_version": RULES}


def referral_body() -> dict:
    return {"incident_id": INCIDENT_ID, "incident_revision": REVISION, "patient": patient([observation()]),
            "origin": ORIGIN, "dataset_version": DATASET, "rules_version": RULES}


def navigation_body(destination: str) -> dict:
    return {"incident_id": INCIDENT_ID, "origin": ORIGIN, "destination_hospital_id": destination,
            "dataset_version": DATASET}


def mock_hospital_ids() -> list[str]:
    scenarios = json.loads((FIXTURES / "scenarios.synthetic.json").read_text(encoding="utf-8"))["scenarios"]
    return [s["hospital"]["hospital_id"] for s in scenarios]


def make_app(settings: V2Settings | None = None) -> FastAPI:
    app = FastAPI()
    install(app, settings or V2Settings())
    return app


def ws_client(app: FastAPI) -> _GracefulClient:
    """WebSocket client with graceful teardown (see test_voice_gateway._Socket)."""
    app.add_middleware(_Finished)
    return _GracefulClient(TestClient(app))


# ---- boot and health ----------------------------------------------------------------------------

def test_mock_app_boots_with_no_keys_and_v1_health_is_unchanged(monkeypatch):
    clean_env(monkeypatch)
    client = TestClient(main_app)
    v2 = client.get("/v2/health")
    assert v2.status_code == 200
    assert v2.json()["services"] == {"database": "mock", "routing": "mock", "voice": "mock"}
    v1 = client.get("/v1/health")
    assert v1.status_code == 200
    assert v1.json()["status"] == "ok" and set(v1.json()) == {"status", "time"}


def test_health_never_shows_secret_values(monkeypatch):
    clean_env(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET_KEY)
    monkeypatch.setenv("SARVAM_API_KEY", SECRET_SARVAM)
    body = TestClient(make_app()).get("/v2/health").text
    assert SECRET_KEY not in body and SECRET_SARVAM not in body
    assert "ANTHROPIC_API_KEY" not in body and "SARVAM_API_KEY" not in body


# ---- every REST endpoint once -------------------------------------------------------------------

def test_every_rest_endpoint_once_with_contract_bodies(monkeypatch):
    clean_env(monkeypatch)
    client = TestClient(make_app())
    hospital = mock_hospital_ids()[0]

    health = client.get("/v2/health")
    assert health.status_code == 200
    assert_contract("healthResponse", health.json())

    manifest = client.get("/v2/dataset/manifest")
    assert manifest.status_code == 200
    assert_contract("datasetManifest", manifest.json())

    nearby = client.post("/v2/hospitals/nearby", json={"origin": CHENNAI, "limit": 3, "dataset_version": DATASET})
    assert nearby.status_code == 200
    assert_contract("nearbyResponse", nearby.json())

    detail = client.get(f"/v2/hospitals/{hospital}")
    assert detail.status_code == 200
    assert_contract("hospitalDetailsResponse", detail.json())

    assessment = client.post("/v2/assessment", json=assessment_body())
    assert assessment.status_code == 200
    assert_contract("assessmentResponse", assessment.json())

    referral = client.post("/v2/referrals/evaluate", json=referral_body())
    assert referral.status_code == 200
    assert_contract("referralResult", referral.json())

    navigation = client.post("/v2/navigation/route", json=navigation_body(hospital))
    assert navigation.status_code == 200
    assert_contract("navigationRoute", navigation.json())

    guidance = client.post("/v2/guidance", json={"guidance_ids": ["G-1"], "language": "en", "rules_version": RULES})
    assert guidance.status_code == 200
    assert_contract("guidanceResponse", guidance.json())

    if RELEASE_READY:
        asset = client.get(f"/v2/assets/{DATASET}/data_quality_report.md")
        assert asset.status_code == 200
        assert hashlib.sha256(asset.content).hexdigest() == asset.headers["x-content-sha256"]


# ---- voice WebSocket: one mock streaming turn ---------------------------------------------------

def _envelope(session_id: str | None, kind: str, sequence: int, payload: dict, *, turn_id=None,
              revision: int | None = REVISION) -> dict:
    return {"protocol_version": "2.0", "type": kind, "session_id": session_id, "turn_id": turn_id,
            "incident_revision": revision, "sequence": sequence, "timestamp": TS, "payload": payload}


def test_voice_websocket_completes_one_mock_streaming_turn(monkeypatch):
    clean_env(monkeypatch)
    client = ws_client(make_app())
    with client.websocket_connect("/v2/ws/voice") as ws:
        ws.send_json(_envelope(None, "session.start", 0,
                               {"language": "tanglish", "incident_id": INCIDENT_ID}, revision=None))
        ready = json.loads(ws.receive()["text"])
        assert ready["type"] == "session.ready" and is_valid_event(ready)
        sid = ready["session_id"]
        ws.send_json(_envelope(sid, "context.update", 1, {"incident": INCIDENT}))
        ws.send_json(_envelope(sid, "audio.start", 2,
                               {"format": "pcm_s16le", "sample_rate_hz": 16000, "channels": 1}, turn_id="T-1"))
        ws.send_bytes(bytes(3200))
        ws.send_json(_envelope(sid, "audio.commit", 3, {}, turn_id="T-1"))
        kinds: list[str] = []
        while True:
            message = ws.receive()
            if message.get("bytes") is not None:
                kinds.append("BYTES")
                continue
            event = json.loads(message["text"])
            assert is_valid_event(event), event
            kinds.append(event["type"])
            if event["type"] == "audio.output.end":
                break
        ws.send_json(_envelope(sid, "session.end", 4, {}))
        closing = json.loads(ws.receive()["text"])
        assert closing["type"] == "session.closed" and closing["payload"]["reason"] == "client_ended"
        close = ws.receive()
        assert close["type"] == "websocket.close" and close.get("code") in (None, 1000)
    assert "transcript.final" in kinds and "audio.output.start" in kinds and "BYTES" in kinds


def test_voice_rate_limit_closes_session_with_retryable_error():
    app = make_app()
    # A frozen clock: the bucket never refills, so the third client message is always over the limit.
    app.state.v2_ws_limiter = KeyedRateLimiter(2, 1.0, clock=lambda: 0.0)
    client = ws_client(app)
    with client.websocket_connect("/v2/ws/voice") as ws:
        ws.send_json(_envelope(None, "session.start", 0,
                               {"language": "tanglish", "incident_id": INCIDENT_ID}, revision=None))
        sid = json.loads(ws.receive()["text"])["session_id"]
        ws.send_json(_envelope(sid, "context.update", 1, {"incident": INCIDENT}))   # token 1
        ws.send_json(_envelope(sid, "audio.start", 2,
                               {"format": "pcm_s16le", "sample_rate_hz": 16000, "channels": 1}, turn_id="T-1"))  # token 2
        ws.send_json(_envelope(sid, "audio.commit", 3, {}, turn_id="T-1"))  # over the limit
        error = json.loads(ws.receive()["text"])
        assert is_valid_event(error)
        assert error["type"] == "error"
        assert error["payload"]["error"]["code"] == "RATE_LIMITED"
        assert error["payload"]["error"]["retryable"] is True
        assert error["payload"]["recoverable"] is False
        closed = json.loads(ws.receive()["text"])
        assert closed["type"] == "session.closed" and closed["payload"]["reason"] == "error"
        close = ws.receive()
        assert close["type"] == "websocket.close" and close.get("code") == 1008
    assert len(app.state.v2_ws_limiter) == 0, "the session's bucket is released on close"


# ---- REST rate limit ----------------------------------------------------------------------------

def test_rest_rate_limit_returns_429_with_error_envelope(monkeypatch):
    clean_env(monkeypatch)
    monkeypatch.setenv("RATE_LIMIT_REST_BURST", "2")
    monkeypatch.setenv("RATE_LIMIT_REST_PER_MINUTE", "1")  # one token per minute: the third call is refused
    client = TestClient(make_app())
    assert client.get("/v2/health").status_code == 200
    assert client.get("/v2/health").status_code == 200
    limited = client.get("/v2/health")
    assert_envelope(limited, "RATE_LIMITED", 429, retryable=True)
    assert int(limited.headers["retry-after"]) >= 1


# ---- dataset manifest adapter -------------------------------------------------------------------

@pytest.mark.skipif(not RELEASE_READY, reason="statewide-001 release folder not present")
def test_release_manifest_converts_to_contract_shape():
    release = json.loads((RELEASE / "manifest.json").read_text(encoding="utf-8"))
    converted = to_dataset_manifest(release)
    DatasetManifest.model_validate(converted)
    assert_contract("datasetManifest", converted)
    assert converted["version"] == DATASET
    assert converted["hospital_count"] == release["counts"]["hospitals"] == 2569
    assert converted["district_count"] == release["sqlite_row_counts"]["v2_district"] == 38
    assert converted["source_cutoff"] is None
    assets = {a["filename"]: a for a in converted["assets"]}
    assert set(assets) == {a["name"] for a in release["assets"]}
    assert assets["data_quality_report.md"]["content_type"] == "text/markdown; charset=utf-8"
    assert assets["tamil_nadu_hospitals.db"]["content_type"] == "application/octet-stream"
    assert assets["tamil_nadu_hospitals.db"]["url"] == f"/v2/assets/{DATASET}/tamil_nadu_hospitals.db"
    assert assets["tamil_nadu_hospitals.db"]["size_bytes"] == 99258368


def test_release_manifest_adapter_rejects_what_it_cannot_convert():
    release = {"dataset_version": "statewide-001", "schema_version": "2.0.0", "generated_at": TS,
               "synthetic": False, "demo": True, "assets": [], "counts": {}, "sqlite_row_counts": {}}
    with pytest.raises(ReleaseManifestError, match="district_count|does not convert"):
        to_dataset_manifest(release)
    missing_counts = copy.deepcopy(release)
    del missing_counts["counts"]
    with pytest.raises(ReleaseManifestError, match="no counts"):
        to_dataset_manifest(missing_counts)


def test_load_release_manifest_checks_folder_and_version(tmp_path):
    assert load_release_manifest(tmp_path, "statewide-001") is None
    folder = tmp_path / "statewide-001"
    folder.mkdir()
    (folder / "manifest.json").write_text(json.dumps({"dataset_version": "demo-002"}), encoding="utf-8")
    with pytest.raises(ReleaseManifestError, match="does not match its folder"):
        load_release_manifest(tmp_path, "statewide-001")


@pytest.mark.skipif(not RELEASE_READY, reason="statewide-001 release folder not present")
def test_mock_manifest_serves_the_configured_release_not_the_fixture(tmp_path, monkeypatch):
    clean_env(monkeypatch)
    folder = tmp_path / DATASET
    folder.mkdir()
    (folder / "manifest.json").write_bytes((RELEASE / "manifest.json").read_bytes())
    monkeypatch.setenv("DATASET_DIR", str(tmp_path))
    release_body = TestClient(make_app()).get("/v2/dataset/manifest").json()
    assert release_body["hospital_count"] == 2569
    assert {a["filename"] for a in release_body["assets"]} == {a["name"] for a in json.loads(
        (RELEASE / "manifest.json").read_text(encoding="utf-8"))["assets"]}

    empty = tmp_path / "empty"
    empty.mkdir()
    monkeypatch.setenv("DATASET_DIR", str(empty))
    fixture_body = TestClient(make_app()).get("/v2/dataset/manifest").json()
    assert fixture_body["hospital_count"] != 2569
    assert fixture_body["assets"] == []


# ---- import then serve (real statewide-001 release) ---------------------------------------------------

@pytest.mark.skipif(not RELEASE_READY, reason="statewide-001 release folder not present")
def test_import_release_then_serve_hospital_detail_in_real_mode(tmp_path, monkeypatch):
    # The release database is a git-ignored build product; CI does not have it.
    if not (RELEASE / "tamil_nadu_hospitals.db").exists():
        pytest.skip("release database not built in this checkout")
    clean_env(monkeypatch)
    db = tmp_path / "golden-v2.db"
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--release-dir", str(RELEASE), "--db-path", str(db)],
        check=False, capture_output=True, text=True, timeout=600, cwd=ROOT,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    summary = json.loads(result.stdout.strip().splitlines()[-1])
    assert summary["status"] in ("activated", "unchanged")
    assert summary["dataset_version"] == DATASET

    release = json.loads((RELEASE / "tamil_nadu_hospitals.json").read_text(encoding="utf-8"))
    hospital_id = release["hospitals"][0]["hospital_id"]

    monkeypatch.setenv("SERVICE_MODE", "real")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db.as_posix()}")
    monkeypatch.setenv("OSRM_URL", "http://osrm.test:5000")
    monkeypatch.setenv("DEMO_MODE", "false")
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173")
    app = FastAPI()
    install(app, load_settings())
    client = TestClient(app)

    detail = client.get(f"/v2/hospitals/{hospital_id}")
    assert detail.status_code == 200, detail.text
    assert_contract("hospitalDetailsResponse", detail.json())
    assert detail.json()["hospital"]["hospital_id"] == hospital_id

    manifest = client.get("/v2/dataset/manifest").json()
    assert_contract("datasetManifest", manifest)
    assert manifest["version"] == DATASET and manifest["hospital_count"] == 2569

    health = client.get("/v2/health").json()
    assert health["services"]["database"] == "configured"
    assert "mock" not in health["services"].values()
