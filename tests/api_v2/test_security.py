"""M2-05 security tests: startup validation, log redaction, rate limits, body size, CORS, health.

Fake secrets only. Every value below is a synthetic placeholder string, not a provider key.
"""
from __future__ import annotations

import json
import logging
from io import StringIO
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.v2 import install
from api.v2.config import V2Settings, load_settings
from api.v2.security import (
    KeyedRateLimiter,
    RedactingFilter,
    StartupConfigError,
    TokenBucket,
    install_security,
    redact,
    validate_startup,
)

ROOT = Path(__file__).resolve().parents[2]
DOMAIN = json.loads((ROOT / "contracts" / "v2" / "domain.schema.json").read_text(encoding="utf-8"))
ERROR_CODES = set(DOMAIN["$defs"]["apiErrorCode"]["enum"])

FAKE_LLM_KEY = "sk-ant-api03-FAKETESTVALUE0123456789abcdef"
FAKE_SARVAM_KEY = "sarvamFAKETESTVALUE0123456789abcdef"
REAL_DB = "sqlite:///data/out/golden-v2.db"
REAL_OSRM = "http://osrm:5000"


def _real(**overrides) -> V2Settings:
    base = {"service_mode": "real", "demo_mode": False, "database_url": REAL_DB,
            "cors_origins": ("https://app.example.test",)}
    base.update(overrides)
    return V2Settings(**base)


def _env(**values: str) -> dict[str, str]:
    base = {"OSRM_URL": REAL_OSRM}
    base.update(values)
    return base


def _app(settings: V2Settings, env: dict[str, str] | None = None) -> FastAPI:
    app = FastAPI()
    install(app, settings)
    install_security(app, settings, env if env is not None else {})
    return app


# ---- startup validation -------------------------------------------------------


def test_real_mode_missing_database_url_is_refused():
    with pytest.raises(StartupConfigError) as exc:
        validate_startup(_real(database_url=None), _env())
    assert "DATABASE_URL" in str(exc.value)


def test_real_mode_missing_osrm_url_is_refused():
    with pytest.raises(StartupConfigError) as exc:
        validate_startup(_real(), {})
    assert "OSRM_URL" in str(exc.value)


def test_placeholder_provider_key_is_refused_and_value_not_shown():
    placeholder = "your-anthropic-key-goes-here"
    env = _env(ENABLE_REAL_LLM="true", ANTHROPIC_API_KEY=placeholder)
    with pytest.raises(StartupConfigError) as exc:
        validate_startup(_real(), env)
    message = str(exc.value)
    assert "ANTHROPIC_API_KEY" in message
    assert placeholder not in message


def test_missing_provider_key_is_refused_only_when_adapter_enabled():
    with pytest.raises(StartupConfigError) as exc:
        validate_startup(_real(), _env(ENABLE_REAL_VOICE="true"))
    assert "SARVAM_API_KEY" in str(exc.value)
    # Voice off: no key needed.
    validate_startup(_real(), _env())


def test_wildcard_cors_is_refused_in_real_mode():
    with pytest.raises(StartupConfigError) as exc:
        validate_startup(_real(cors_origins=("*",)), _env())
    assert "CORS_ORIGINS" in str(exc.value)


def test_demo_with_real_adapter_is_refused_by_default():
    settings = _real(demo_mode=True)
    env = _env(ENABLE_REAL_LLM="true", ANTHROPIC_API_KEY=FAKE_LLM_KEY)
    with pytest.raises(StartupConfigError) as exc:
        validate_startup(settings, env)
    assert "DEMO_MODE" in str(exc.value)


def test_demo_with_real_adapter_allowed_only_with_explicit_override():
    settings = _real(demo_mode=True)
    env = _env(ENABLE_REAL_VOICE="true", SARVAM_API_KEY=FAKE_SARVAM_KEY, VAKYAM_API_KEY="vakyam-test-FAKE-0000000000",
               ALLOW_UNSAFE_DEMO_WITH_REAL="true")
    sec = validate_startup(settings, env)
    assert sec.allow_unsafe_demo_with_real is True


def test_valid_real_mode_starts():
    sec = validate_startup(_real(), _env(ENABLE_REAL_LLM="true", ANTHROPIC_API_KEY=FAKE_LLM_KEY))
    assert sec.enable_real_llm is True and sec.enable_real_voice is False


def test_mock_mode_starts_with_no_keys():
    validate_startup(V2Settings(), {})
    validate_startup(load_settings({"SERVICE_MODE": "mock"}), {})
    app = _app(V2Settings(), {})
    assert TestClient(app).get("/v2/health").status_code == 200


def test_invalid_flag_names_the_variable():
    with pytest.raises(StartupConfigError) as exc:
        validate_startup(V2Settings(), {"ENABLE_REAL_LLM": "maybe"})
    assert "ENABLE_REAL_LLM" in str(exc.value)


def test_invalid_limit_names_the_variable():
    with pytest.raises(StartupConfigError) as exc:
        validate_startup(V2Settings(), {"MAX_REQUEST_BODY_BYTES": "-5"})
    assert "MAX_REQUEST_BODY_BYTES" in str(exc.value)


# ---- log redaction ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "leaked"),
    [
        ("key is sk-ant-api03-FAKETESTVALUE0123456789", "FAKETESTVALUE"),
        ("ANTHROPIC_API_KEY=abcdef0123456789secretvalue", "abcdef0123456789secretvalue"),
        ("SARVAM_API_KEY: 'sarvamFAKE0123456789'", "sarvamFAKE0123456789"),
        ("Authorization: Bearer tokenvalue123456", "tokenvalue123456"),
        ("caller 9876543210 asked", "9876543210"),
        ("caller +91 98765 43210 asked", "98765 43210"),
        ("reporter jane.doe@example.org", "jane.doe@example.org"),
        ("at 13.0827 80.2707", "13.0827"),
        ("at 13.082712 80.270799", "80.270799"),
    ],
)
def test_redaction_removes_sensitive_values(raw, leaked):
    out = redact(raw)
    assert leaked not in out
    assert "REDACTED" in out


@pytest.mark.parametrize(
    "safe",
    [
        "request completed in 42 ms",
        "version 2.0 on dataset statewide-001",
        "sequence 12 type session.start",
        "coordinates rounded to 13.08",
        "date 2026-12-19 10:00",
    ],
)
def test_redaction_keeps_ordinary_text(safe):
    assert redact(safe) == safe


def test_logging_filter_redacts_message_args_and_traceback():
    stream = StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(RedactingFilter())
    logger = logging.getLogger("golden_hour.test_redaction")
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)
    try:
        logger.info("login from %s at %s", "jane@example.org", "13.082712")
        try:
            raise ValueError("bad token sk-ant-api03-FAKETESTVALUE0123456789")
        except ValueError:
            logger.exception("failed")
    finally:
        logger.handlers = []
    text = stream.getvalue()
    assert "jane@example.org" not in text
    assert "13.082712" not in text
    assert "FAKETESTVALUE" not in text
    assert "REDACTED" in text


# ---- rate limits -----------------------------------------------------------------------


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_token_bucket_refills_over_time():
    clock = _Clock()
    bucket = TokenBucket(2, 1.0, clock=clock)
    assert bucket.try_take() == 0.0
    assert bucket.try_take() == 0.0
    assert bucket.try_take() > 0.0
    clock.now += 1.0
    assert bucket.try_take() == 0.0


def test_keyed_limiter_isolates_keys_and_forgets_sessions():
    clock = _Clock()
    limiter = KeyedRateLimiter(1, 0.5, clock=clock)
    assert limiter.try_take("session-a") == 0.0
    assert limiter.try_take("session-a") > 0.0
    assert limiter.try_take("session-b") == 0.0
    limiter.forget("session-a")
    assert limiter.try_take("session-a") == 0.0


def test_rest_burst_gets_429_with_standard_envelope():
    env = _env(RATE_LIMIT_REST_BURST="3", RATE_LIMIT_REST_PER_MINUTE="1")
    client = TestClient(_app(V2Settings(), env))
    statuses = [client.get("/v2/health").status_code for _ in range(4)]
    assert statuses[:3] == [200, 200, 200]
    response = client.get("/v2/health")
    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) >= 1
    error = response.json()["error"]
    assert error["code"] == "RATE_LIMITED"
    assert error["code"] in ERROR_CODES
    assert error["retryable"] is True
    assert error["request_id"]


def test_rest_rate_limit_does_not_touch_v1_paths():
    env = _env(RATE_LIMIT_REST_BURST="1", RATE_LIMIT_REST_PER_MINUTE="1")
    app = _app(V2Settings(), env)

    @app.get("/v1/ping")
    def ping():
        return {"ok": True}

    client = TestClient(app)
    assert all(client.get("/v1/ping").status_code == 200 for _ in range(5))


# ---- request size -----------------------------------------------------------------------


def test_oversize_body_with_content_length_gets_413_envelope():
    env = _env(MAX_REQUEST_BODY_BYTES="1024")
    client = TestClient(_app(V2Settings(), env))
    response = client.post("/v2/hospitals/nearby", content=b"x" * 2048,
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 413
    error = response.json()["error"]
    assert error["code"] == "INVALID_REQUEST"
    assert error["code"] in ERROR_CODES
    assert error["details"] == {"max_bytes": 1024}


def test_oversize_chunked_body_gets_413_envelope():
    env = _env(MAX_REQUEST_BODY_BYTES="1024")
    client = TestClient(_app(V2Settings(), env))
    chunks = (b"x" * 100 for _ in range(40))
    response = client.post("/v2/hospitals/nearby", content=chunks,
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 413
    assert response.json()["error"]["code"] in ERROR_CODES


def test_default_256_kb_limit_is_enforced():
    client = TestClient(_app(V2Settings(), _env()))
    response = client.post("/v2/hospitals/nearby", content=b"x" * (256 * 1024 + 1),
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 413


def test_body_within_limit_reaches_the_route():
    client = TestClient(_app(V2Settings(), _env(MAX_REQUEST_BODY_BYTES="1024")))
    response = client.post("/v2/hospitals/nearby", content=b"{}",
                           headers={"Content-Type": "application/json"})
    assert response.status_code == 422  # validation error from the route, not the size limit
    assert response.json()["error"]["code"] == "INVALID_REQUEST"


# ---- CORS and health -----------------------------------------------------------------------


def test_health_contains_no_secret_values(monkeypatch):
    fake_secret = "FAKESECRETVALUE-do-not-echo-9f8e7d"
    monkeypatch.setenv("ANTHROPIC_API_KEY", fake_secret)
    monkeypatch.setenv("SARVAM_API_KEY", fake_secret)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{fake_secret}.db")
    client = TestClient(_app(V2Settings(), {}))
    response = client.get("/v2/health")
    assert response.status_code == 200
    assert fake_secret not in response.text
    body = response.json()
    assert set(body) <= {"status", "api_version", "dataset_version", "services"}
    assert set(body["services"]) == {"database", "routing", "voice"}


def test_real_mode_refuses_wildcard_cors_at_install(monkeypatch):
    monkeypatch.setenv("OSRM_URL", REAL_OSRM)
    settings = _real(cors_origins=("*",))
    with pytest.raises(StartupConfigError, match="CORS_ORIGINS"):
        install(FastAPI(), settings)


def test_real_voice_requires_vakyam_key_at_startup():
    with pytest.raises(StartupConfigError) as exc:
        validate_startup(_real(), _env(ENABLE_REAL_VOICE="true", SARVAM_API_KEY=FAKE_SARVAM_KEY))
    assert "VAKYAM_API_KEY" in str(exc.value)
    assert FAKE_SARVAM_KEY not in str(exc.value)
