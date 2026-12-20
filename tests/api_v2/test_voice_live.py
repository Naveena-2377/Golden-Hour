"""Real-mode behaviour of the voice socket, the assessment gate and the observation-proposal route. Owner: M1/M2.

No network and no provider keys. Real mode is built with install(); provider classes are replaced in the
route module with fakes where a successful call is needed. Run:
  PYTHONPATH=. pytest tests/api_v2/test_voice_live.py -q -p no:cacheprovider
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.v2.routes.assessment as assessment_route
from api.v2.config import V2Settings
from api.v2 import install
from api.v2.voice_gateway import get_voice_service_for_ws
from core_v2.providers import ExtractionResult
from core_v2.providers.llm import validate_extraction_output

ROOT = Path(__file__).resolve().parents[2]
INCIDENT_ID = json.loads((ROOT / "contracts" / "v2" / "fixtures" / "incident.synthetic.json").read_text("utf-8"))[
    "incident_id"]
PROPOSE = "/v2/assessment/observations"


def _real_app(monkeypatch, *, llm: bool = False, voice: bool = False, demo: bool = False) -> FastAPI:
    monkeypatch.setenv("SERVICE_MODE", "real")
    monkeypatch.setenv("OSRM_URL", "http://127.0.0.1:5000")
    monkeypatch.setenv("ENABLE_REAL_LLM", "true" if llm else "false")
    monkeypatch.setenv("ENABLE_REAL_VOICE", "true" if voice else "false")
    if llm:
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-FAKE-KEY-0000000000")
    if voice:
        monkeypatch.setenv("SARVAM_API_KEY", "sarvam-test-FAKE-0000000000")
    settings = V2Settings(service_mode="real", demo_mode=demo, database_url="sqlite:///unused.db",
                          osrm_url="http://127.0.0.1:5000", enable_real_llm=llm, enable_real_voice=voice)
    app = FastAPI()
    install(app, settings)
    return app


def _error_body(response) -> dict:
    return response.json()["error"]


# ---- assessment gate and guidance ---------------------------------------------------------------

def test_care_profile_is_503_not_configured_with_the_rule_reason(monkeypatch):
    client = TestClient(_real_app(monkeypatch))
    response = client.post("/v2/assessment", json={})
    assert response.status_code == 503
    error = _error_body(response)
    assert error["code"] == "PROVIDER_UNAVAILABLE"
    assert error["retryable"] is False
    assert error["details"]["state"] == "not_configured"
    assert error["details"]["reason"] == "approved assessment rule not available"
    assert "care_profile" not in response.text


def test_guidance_stays_unavailable_in_real_mode(monkeypatch):
    client = TestClient(_real_app(monkeypatch, demo=True))
    response = client.post("/v2/guidance", json={"incident_id": INCIDENT_ID, "incident_revision": 0,
                                                  "rules_version": "1.0"})
    assert response.status_code == 503
    assert _error_body(response)["details"]["state"] == "not_configured"


def test_observation_proposals_refuse_with_not_configured_when_flag_is_off(monkeypatch):
    client = TestClient(_real_app(monkeypatch, llm=False))
    response = client.post(PROPOSE, json={"transcript": "difficulty breathing", "language": "en",
                                          "patient_id": "P1", "turn_id": "T-1", "incident_revision": 1})
    assert response.status_code == 503
    error = _error_body(response)
    assert error["details"]["state"] == "not_configured"
    assert error["details"]["reason"] == "provider_disabled"


class _FakeExtractor:
    def __init__(self, reply: dict | None = None, error: Exception | None = None) -> None:
        self.reply = reply
        self.error = error

    async def extract(self, request):
        if self.error is not None:
            raise self.error
        obs = validate_extraction_output(self.reply, patient_id=request.patient_id, turn_id=request.turn_id)
        return ExtractionResult(observations=obs, dropped=1)


def test_observation_proposals_return_domain_shape_and_drop_count(monkeypatch):
    reply = {"observations": [{"code": "breathing_difficulty", "value": True}]}
    monkeypatch.setattr(assessment_route, "AnthropicLLMExtractor", lambda: _FakeExtractor(reply))
    client = TestClient(_real_app(monkeypatch, llm=True))
    response = client.post(PROPOSE, json={"transcript": "difficulty breathing", "language": "en",
                                          "patient_id": "P1", "turn_id": "T-1", "incident_revision": 1})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "proposed" and body["requires_confirmation"] is True
    assert body["dropped_outside_vocabulary"] == 1
    obs = body["observations"][0]
    assert set(obs) == {"observation_id", "code", "value", "status", "source", "observed_at"}
    assert obs["status"] == "reported"
    assert "care_profile" not in body and "destination" not in body


def test_observation_proposals_map_provider_failure_to_retryable_envelope(monkeypatch):
    from core_v2.errors import RequestTimeout

    monkeypatch.setattr(assessment_route, "AnthropicLLMExtractor",
                        lambda: _FakeExtractor(error=RequestTimeout("LLM provider timed out")))
    client = TestClient(_real_app(monkeypatch, llm=True))
    response = client.post(PROPOSE, json={"transcript": "x", "language": "en", "patient_id": "P1",
                                          "turn_id": "T-1", "incident_revision": 1})
    assert response.status_code == 504
    assert _error_body(response)["code"] == "REQUEST_TIMEOUT"
    assert _error_body(response)["retryable"] is True


def test_observation_proposals_reject_unknown_fields_and_bad_language(monkeypatch):
    client = TestClient(_real_app(monkeypatch, llm=True))
    base = {"transcript": "x", "language": "en", "patient_id": "P1", "turn_id": "T-1", "incident_revision": 1}
    assert client.post(PROPOSE, json={**base, "destination": "H1"}).status_code == 422
    assert client.post(PROPOSE, json={**base, "language": "fr"}).status_code == 422


def test_observation_proposals_mock_mode_uses_the_keyword_extractor(monkeypatch):
    monkeypatch.setenv("SERVICE_MODE", "mock")
    app = FastAPI()
    install(app, V2Settings(service_mode="mock"))
    client = TestClient(app)
    response = client.post(PROPOSE, json={"transcript": "breathing is hard", "language": "en",
                                          "patient_id": "P1", "turn_id": "T-1", "incident_revision": 1})
    assert response.status_code == 200
    assert [o["code"] for o in response.json()["observations"]] == ["breathing_difficulty"]


# ---- voice socket in real mode --------------------------------------------------------------------

def _session_start() -> str:
    return json.dumps({
        "protocol_version": "2.0", "type": "session.start", "session_id": None, "turn_id": None,
        "incident_revision": None, "sequence": 0, "timestamp": "2026-12-20T10:00:00Z",
        "payload": {"language": "en", "incident_id": INCIDENT_ID},
    })


def test_voice_socket_reports_unavailable_when_voice_flag_is_off(monkeypatch):
    app = _real_app(monkeypatch, voice=False)
    client = TestClient(app)
    with client.websocket_connect("/v2/ws/voice") as ws:
        ws.send_text(_session_start())
        event = json.loads(ws.receive_text())
    assert event["type"] == "error"
    error = event["payload"]["error"]
    assert error["code"] == "PROVIDER_UNAVAILABLE"
    assert error["retryable"] is True
    assert event["payload"]["recoverable"] is True
    assert "ENABLE_REAL_VOICE" in error["message"]
    assert "sarvam" not in error["message"].lower() and "sk-" not in error["message"]


def test_real_mode_dependency_returns_the_live_service(monkeypatch):
    from core_v2.providers import LiveVoiceService

    monkeypatch.setenv("SERVICE_MODE", "real")
    assert isinstance(get_voice_service_for_ws(), LiveVoiceService)


@pytest.mark.parametrize("mode", ["live", ""])
def test_unknown_service_mode_is_refused_for_voice(monkeypatch, mode):
    monkeypatch.setenv("SERVICE_MODE", mode or "nonsense")
    with pytest.raises(RuntimeError):
        get_voice_service_for_ws()
