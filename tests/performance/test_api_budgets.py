"""Performance budgets for the Golden Hour 2.0 API (owner: performance suite).

Every test prints its measured numbers (run with `-s` or `-rA` to see them). Budgets are explicit constants
below. Rule for the database-backed latency budgets: budget = max(FLOOR_MS, 3 x measured p95), with a floor of
300 ms. The measured values and the resulting budgets are recorded next to the constants below. The health
(100 ms) and pack (500,000 bytes) budgets are fixed requirements, not derived.

Skips are explicit: a missing local release database or pack skips with its reason. Nothing here calls OSRM
or a provider. Referral timing uses a fake routing client that never touches the network.

Rate limits are raised through environment variables for this process only, so the timings measure the
handlers and not the 429 limiter. Every response is asserted to be 200 so a limiter reject cannot pass silently.
"""

from __future__ import annotations

import math
import statistics
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.v2 import install
from api.v2.config import V2Settings
from api.v2.dependencies import build_services
from api.v2.referral_engine import build_real_referral_service, load_rules_version

REPO_ROOT = Path(__file__).resolve().parents[2]
RELEASE_DB = REPO_ROOT / "data" / "out" / "golden-v2.db"
STATEWIDE_PACK = REPO_ROOT / "data" / "out" / "packs" / "tn-statewide" / "2026.12.1.json"
DATASET = "statewide-001"
CHENNAI = {"lat": 13.0827, "lon": 80.2707}
INCIDENT = "3f2a9c1e-7b4d-4e8a-9c2f-1a5b6c7d8e90"
TS = "2026-12-20T10:00:00Z"
ROUNDS = 50  # requests per latency measurement
WARMUP = 3

# ---- budgets (see module docstring for the rule) -----------------------------------------------
FLOOR_MS = 300.0
# Measured 2026-12-20 on this machine (release DB, 50 requests, 3 warm-up):
#   nearby p95 50.87 ms -> 3x = 152.6 ms, floor applies -> 300 ms (requirement: under 300 ms)
#   detail p95 34.99 ms -> 3x = 105.0 ms, floor applies -> 300 ms
#   referral p95 303.33 ms (10 runs, fake routing) -> 3x = 910.0 ms, above the floor -> 910 ms
NEARBY_P95_BUDGET_MS = max(FLOOR_MS, 3 * 50.87)
DETAIL_P95_BUDGET_MS = max(FLOOR_MS, 3 * 34.99)
REFERRAL_P95_BUDGET_MS = max(FLOOR_MS, 3 * 303.33)
REFERRAL_ROUNDS = 10
HEALTH_P95_BUDGET_MS = 100.0  # requirement: under 100 ms
PACK_BYTES_BUDGET = 500_000  # requirement: statewide pack under 500,000 bytes

# Rate limits are raised for this process so the 429 limiter cannot distort timings.
_RAISED_LIMITS = {"RATE_LIMIT_REST_BURST": "1000000", "RATE_LIMIT_REST_PER_MINUTE": "100000000"}


@pytest.fixture(autouse=True)
def _raised_rate_limits(monkeypatch):
    for key, value in _RAISED_LIMITS.items():
        monkeypatch.setenv(key, value)


def p95_ms(samples_s: list[float]) -> float:
    """Nearest-rank 95th percentile in milliseconds."""
    ordered = sorted(samples_s)
    rank = math.ceil(0.95 * len(ordered)) - 1
    return ordered[rank] * 1000.0


def _report(label: str, samples_s: list[float], budget_ms: float) -> float:
    p95 = p95_ms(samples_s)
    print(
        f"\n[perf] {label}: n={len(samples_s)} p50={statistics.median(samples_s) * 1000:.2f} ms "
        f"p95={p95:.2f} ms max={max(samples_s) * 1000:.2f} ms budget={budget_ms:.0f} ms"
    )
    return p95


def _time_calls(call, rounds: int) -> list[float]:
    for _ in range(WARMUP):
        call()
    samples = []
    for _ in range(rounds):
        start = time.perf_counter()
        response = call()
        samples.append(time.perf_counter() - start)
        assert response.status_code == 200, response.text
    return samples


def _real_app(*, referral_routing: Any | None = None) -> FastAPI:
    settings = V2Settings(
        service_mode="real",
        demo_mode=False,  # real configuration; the dataclass default is demo
        database_url=f"sqlite:///{RELEASE_DB.as_posix()}",
        osrm_url="http://127.0.0.1:5000",  # validated at startup only; no request in these tests calls it
        dataset_version=DATASET,
    )
    app = FastAPI()
    install(app, settings)
    if referral_routing is not None:
        services = build_services(replace(settings, osrm_url=None))  # repository only; referral stays unwired
        repo = services.hospital_repository
        referral = build_real_referral_service(
            repo, referral_routing, dataset_version=DATASET, clinical_rules_approved=False, overlay=None,
        )
        app.state.v2_services = replace(services, referral=referral, routing=referral_routing)
    return app


class _FakeRouting:
    """Stands in for the OSRM client. Fixed durations, no network."""

    def estimate(self, origin, destination):
        seconds = 600.0 + (abs(destination["lat"] - origin["lat"]) * 3600.0)
        return {"duration_s": seconds, "distance_m": seconds * 10, "calculated_at": TS,
                "estimated_arrival_at": TS, "engine": "osrm", "traffic_aware": False}


def _skip_without_release() -> None:
    if not RELEASE_DB.is_file():
        pytest.skip("data/out/golden-v2.db not present (local release import output; not built in CI)")


def _sample_hospital_id() -> str:
    from api.v2.repository import SqliteHospitalRepository

    repo = SqliteHospitalRepository(RELEASE_DB)
    found = repo.search(CHENNAI, {})
    assert found, "release database has no hospitals near Chennai"
    return found[0]["hospital_id"]


# ---- (a) nearby search --------------------------------------------------------------------------
def test_nearby_p95_within_budget():
    _skip_without_release()
    client = TestClient(_real_app())
    body = {"origin": CHENNAI, "limit": 20, "dataset_version": DATASET}
    samples = _time_calls(lambda: client.post("/v2/hospitals/nearby", json=body), ROUNDS)
    p95 = _report("POST /v2/hospitals/nearby (limit 20)", samples, NEARBY_P95_BUDGET_MS)
    assert p95 < NEARBY_P95_BUDGET_MS, f"nearby p95 {p95:.1f} ms exceeds budget {NEARBY_P95_BUDGET_MS:.0f} ms"


# ---- (b) hospital detail ------------------------------------------------------------------------
def test_hospital_detail_p95_within_budget():
    _skip_without_release()
    hospital_id = _sample_hospital_id()
    client = TestClient(_real_app())
    url = f"/v2/hospitals/{hospital_id}?dataset_version={DATASET}"
    samples = _time_calls(lambda: client.get(url), ROUNDS)
    p95 = _report("GET /v2/hospitals/{id}", samples, DETAIL_P95_BUDGET_MS)
    assert p95 < DETAIL_P95_BUDGET_MS, f"detail p95 {p95:.1f} ms exceeds budget {DETAIL_P95_BUDGET_MS:.0f} ms"


# ---- (c) referral evaluation with fake routing --------------------------------------------------
def test_referral_evaluation_with_fake_routing_within_budget():
    _skip_without_release()
    client = TestClient(_real_app(referral_routing=_FakeRouting()))
    body = {
        "incident_id": INCIDENT,
        "incident_revision": 1,
        "patient": {"patient_id": "P1", "age_group": "adult", "observations": []},
        "origin": {"lat": CHENNAI["lat"], "lon": CHENNAI["lon"], "captured_at": TS, "source": "gps"},
        "care_requirements": {"codes": ["emergency_department"], "requirements_source": "user_selected"},
        "dataset_version": DATASET,
        "rules_version": load_rules_version(),
    }
    probe = client.post("/v2/referrals/evaluate", json=body)
    assert probe.status_code == 200, probe.text
    samples = _time_calls(lambda: client.post("/v2/referrals/evaluate", json=body), REFERRAL_ROUNDS)
    assert probe.json()["destination_authorized"] is False
    p95 = _report("POST /v2/referrals/evaluate (fake routing)", samples, REFERRAL_P95_BUDGET_MS)
    assert p95 < REFERRAL_P95_BUDGET_MS, f"referral p95 {p95:.1f} ms exceeds budget"


# ---- (d) statewide pack size --------------------------------------------------------------------
def test_statewide_pack_size_under_budget():
    if not STATEWIDE_PACK.is_file():
        pytest.skip("data/out/packs/tn-statewide/2026.12.1.json not present (local pack build output)")
    size = STATEWIDE_PACK.stat().st_size
    print(f"\n[perf] statewide pack bytes={size} budget={PACK_BYTES_BUDGET}")
    assert size < PACK_BYTES_BUDGET, f"statewide pack {size} bytes exceeds {PACK_BYTES_BUDGET}"


# ---- (e) health endpoint ------------------------------------------------------------------------
def test_health_p95_under_100_ms():
    app = FastAPI()
    install(app, V2Settings())  # mock mode: no database or network required
    client = TestClient(app)
    samples = _time_calls(lambda: client.get("/v2/health"), ROUNDS)
    p95 = _report("GET /v2/health", samples, HEALTH_P95_BUDGET_MS)
    assert p95 < HEALTH_P95_BUDGET_MS, f"health p95 {p95:.1f} ms exceeds {HEALTH_P95_BUDGET_MS:.0f} ms"
