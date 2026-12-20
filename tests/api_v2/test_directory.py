"""Tests for the general hospital directory (POST /v2/directory/nearby). Owner: M2.

Real release database when present (data/out/golden-v2.db); otherwise the real-DB tests skip with a reason.
The offline routing case uses a fake routing client (raises RoutingUnavailable) and the real OSRM client
pointed at a closed local port. Routing doubles stand in for OSRM only; no ETA is ever invented by the tests.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.v2 import install
from api.v2.config import V2Settings
from api.v2.directory import (
    AVAILABILITY_NOT_IN_SOURCE,
    DIRECTORY_SCOPE,
    EQUIPMENT_NOT_DOCUMENTED,
    NO_CAPABILITY_REASON,
    ROUTING_FAILURE_LIMIT,
    nearby_directory,
)
from api.v2.routing_osrm import OsrmRoutingClient
from core_v2.errors import RoutingUnavailable

ROOT = Path(__file__).resolve().parents[2]
RELEASE_DB = ROOT / "data" / "out" / "golden-v2.db"
CHENNAI = {"lat": 13.0827, "lon": 80.2707}
NK48_SOURCE = "cmchis_nk48_csv"
KNOWN_SOURCES = {"cmchis_nk48_csv", "cmchis_empanelment_csv", "cmchis_speciality_csv"}


def _release_db() -> Path:
    if not RELEASE_DB.is_file():
        pytest.skip(f"release database not present: {RELEASE_DB.relative_to(ROOT).as_posix()}")
    return RELEASE_DB


class FakeRouting:
    """Routing double with the OsrmRoutingClient.estimate interface. mode='down' raises RoutingUnavailable."""

    def __init__(self, mode: str = "ok") -> None:
        self.mode = mode
        self.calls = 0

    def estimate(self, origin, destination):
        self.calls += 1
        if self.mode == "down":
            raise RoutingUnavailable("OSRM is not reachable")
        seed = int(hashlib.sha256(destination["hospital_id"].encode()).hexdigest()[:8], 16)
        return {
            "duration_s": 60 + seed % 900,
            "distance_m": 1000 + seed % 20000,
            "calculated_at": "2026-12-20T00:00:00Z",
            "estimated_arrival_at": "2026-12-20T00:15:00Z",
            "engine": "osrm",
            "traffic_aware": False,
        }


def _active_version(db: Path) -> str:
    conn = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return conn.execute("SELECT dataset_version FROM v2_dataset_release").fetchone()[0]
    finally:
        conn.close()


def _capability_evidence_rows(db: Path) -> int:
    conn = sqlite3.connect(f"{db.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return conn.execute(
            "SELECT (SELECT COUNT(*) FROM v2_hospital_capability) + "
            "(SELECT COUNT(*) FROM v2_evidence_link WHERE subject_type = 'hospital_capability')"
        ).fetchone()[0]
    finally:
        conn.close()


@pytest.fixture()
def release_db() -> Path:
    return _release_db()


def _app(db: Path, monkeypatch: pytest.MonkeyPatch, *, routing=None, mode: str = "real",
         osrm_url: str | None = None) -> TestClient:
    # Real-mode startup validation reads the process environment and requires OSRM_URL. Set a local placeholder
    # only when the shell has none, so a real .env value is never overridden. The routing client itself comes
    # from the arguments below.
    if mode == "real" and not os.environ.get("OSRM_URL"):
        monkeypatch.setenv("OSRM_URL", "http://127.0.0.1:9")
    app = FastAPI()
    settings = V2Settings(service_mode=mode, demo_mode=False,
                          database_url=f"sqlite:///{db.as_posix()}" if mode == "real" else None,
                          osrm_url=osrm_url)
    install(app, settings)
    if routing is not None:
        app.state.v2_services.routing = routing
    return TestClient(app)


# ---------------------------------------------------------------- directory function (real DB)


def test_directory_returns_records_when_no_capability_evidence_exists(release_db: Path) -> None:
    assert _capability_evidence_rows(release_db) == 0, "premise: release holds no capability evidence"
    out = nearby_directory(release_db, CHENNAI, routing=FakeRouting(), radius_m=25_000, limit=10)
    assert out["returned_count"] == len(out["directory"]) > 0
    assert out["within_radius_count"] >= out["returned_count"]
    assert out["directory_scope"] == DIRECTORY_SCOPE


def test_designation_labels_and_source_ids_are_present(release_db: Path) -> None:
    out = nearby_directory(release_db, CHENNAI, routing=FakeRouting(), radius_m=25_000, limit=50)
    designations = [d for record in out["directory"] for d in record["designations"]]
    assert designations, "directory records must carry designations"
    for d in designations:
        assert d["label"], "every designation has a label"
        assert "listed in source" in d["label"] or "in source" in d["label"]
        assert d["source_ids"], "every designation names its source"
        assert {s["source_id"] for s in d["sources"]} <= KNOWN_SOURCES
    assert any(d["scheme"] == "NK-48" and d["level"] in (1, 2, 3) for d in designations)
    assert any(d["source_ids"] == [NK48_SOURCE] for d in designations)
    for record in out["directory"]:
        for d in record["designations"]:
            assert any(s["retrieved_at"] for s in d["sources"]), "designation keeps a retrieval date"


def test_equipment_is_not_documented_and_never_absent(release_db: Path) -> None:
    out = nearby_directory(release_db, CHENNAI, routing=FakeRouting(), radius_m=25_000, limit=50)
    for record in out["directory"]:
        assert record["verified_equipment"] == EQUIPMENT_NOT_DOCUMENTED
        assert record["verified_equipment_items"] == []
    assert "absent" not in str(out["directory"]).lower()


def test_availability_is_always_not_available_in_source(release_db: Path) -> None:
    out = nearby_directory(release_db, CHENNAI, routing=FakeRouting(), radius_m=25_000, limit=50)
    assert out["directory"]
    assert all(r["current_availability"] == AVAILABILITY_NOT_IN_SOURCE for r in out["directory"])


def test_road_eta_is_osrm_and_ordered_by_duration(release_db: Path) -> None:
    out = nearby_directory(release_db, CHENNAI, routing=FakeRouting(), radius_m=25_000, limit=20)
    etas = [r["road_eta"] for r in out["directory"]]
    assert all(e["status"] == "available" and e["engine"] == "osrm" for e in etas)
    durations = [e["duration_s"] for e in etas]
    assert durations == sorted(durations)
    assert out["ordering"] == "road_eta_then_straight_line_position"


def test_osrm_down_gives_eta_unavailable_and_keeps_directory(release_db: Path) -> None:
    fake = FakeRouting(mode="down")
    out = nearby_directory(release_db, CHENNAI, routing=fake, radius_m=25_000, limit=20)
    assert out["returned_count"] > 0, "routing failure must not empty the directory"
    for record in out["directory"]:
        assert record["road_eta"] == {"status": "unavailable", "reason": "routing_unavailable"} or \
            record["road_eta"]["reason"] == "routing_unavailable_skipped"
        assert "duration_s" not in record["road_eta"]
        assert "distance_m" not in record["road_eta"]
    assert out["road_routing"]["state"] == "unavailable"
    assert out["ordering"] == "straight_line_position_only"
    assert fake.calls <= ROUTING_FAILURE_LIMIT, "circuit breaker stops calls after repeated failures"


def test_real_osrm_client_on_closed_port_gives_eta_unavailable(release_db: Path) -> None:
    client = OsrmRoutingClient("http://127.0.0.1:9", timeout_s=1.0)
    try:
        out = nearby_directory(release_db, CHENNAI, routing=client, radius_m=25_000, limit=5)
    finally:
        client.close()
    assert out["returned_count"] > 0
    assert all(r["road_eta"]["status"] == "unavailable" for r in out["directory"])


def test_transport_error_gives_eta_unavailable(release_db: Path) -> None:
    class Broken:
        def estimate(self, origin, destination):
            raise httpx.ConnectError("refused")

    out = nearby_directory(release_db, CHENNAI, routing=Broken(), radius_m=25_000, limit=5)
    assert all(r["road_eta"]["status"] == "unavailable" for r in out["directory"])


def test_no_routing_client_is_not_configured(release_db: Path) -> None:
    out = nearby_directory(release_db, CHENNAI, routing=None, radius_m=25_000, limit=5)
    assert out["road_routing"]["state"] == "not_configured"
    assert all(r["road_eta"] == {"status": "unavailable", "reason": "routing_not_configured"}
               for r in out["directory"])


def test_directory_is_separate_from_clinical_candidates(release_db: Path) -> None:
    out = nearby_directory(release_db, CHENNAI, routing=FakeRouting(), radius_m=25_000, limit=5)
    assert out["clinically_eligible_candidates"] is None
    assert out["clinically_eligible_reason"] == NO_CAPABILITY_REASON
    assert "candidates" not in out
    assert "referral" not in str(out.keys()).lower()


def test_straight_line_distance_is_never_returned(release_db: Path) -> None:
    out = nearby_directory(release_db, CHENNAI, routing=None, radius_m=25_000, limit=5)
    for record in out["directory"]:
        assert "distance_m" not in record
        assert "straight_line_m" not in str(record)


def test_out_of_range_inputs_are_rejected(release_db: Path) -> None:
    from core_v2.errors import InvalidRequest

    with pytest.raises(InvalidRequest):
        nearby_directory(release_db, {"lat": 99, "lon": 0}, routing=None)
    with pytest.raises(InvalidRequest):
        nearby_directory(release_db, CHENNAI, routing=None, limit=0)
    with pytest.raises(InvalidRequest):
        nearby_directory(release_db, CHENNAI, routing=None, radius_m=0)


# ---------------------------------------------------------------- HTTP endpoint


def test_endpoint_returns_directory_in_real_mode(release_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _app(release_db, monkeypatch, routing=FakeRouting())
    resp = client.post("/v2/directory/nearby", json={"origin": CHENNAI, "radius_m": 25000, "limit": 10})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["dataset_version"] == _active_version(release_db)
    assert body["clinically_eligible_candidates"] is None
    assert body["clinically_eligible_reason"] == NO_CAPABILITY_REASON
    assert body["returned_count"] == len(body["directory"]) > 0


def test_endpoint_with_closed_osrm_port_reports_unavailable_eta(release_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _app(release_db, monkeypatch, osrm_url="http://127.0.0.1:9")
    resp = client.post("/v2/directory/nearby", json={"origin": CHENNAI, "radius_m": 25000, "limit": 5})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["returned_count"] > 0
    assert all(r["road_eta"]["status"] == "unavailable" for r in body["directory"])


def test_endpoint_rejects_invalid_body(release_db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _app(release_db, monkeypatch, routing=FakeRouting())
    assert client.post("/v2/directory/nearby", json={"origin": CHENNAI, "limit": 0}).status_code == 422
    assert client.post("/v2/directory/nearby", json={"origin": CHENNAI, "capability": "icu"}).status_code == 422


def test_endpoint_is_unavailable_in_mock_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    client = _app(Path("unused.db"), monkeypatch, mode="mock")
    resp = client.post("/v2/directory/nearby", json={"origin": CHENNAI, "limit": 5})
    assert resp.status_code == 503
    assert "PROVIDER_UNAVAILABLE" in resp.text


# ---------------------------------------------------------------- real OSRM (real mode, uses .env)


@pytest.mark.skipif(not os.environ.get("OSRM_URL"), reason="OSRM_URL not set (load .env for real-mode run)")
def test_real_osrm_etas_are_road_values_or_unavailable(release_db: Path) -> None:
    url = os.environ["OSRM_URL"].strip()
    client = OsrmRoutingClient(url, timeout_s=5.0)
    try:
        out = nearby_directory(release_db, CHENNAI, routing=client, radius_m=25_000, limit=10)
    finally:
        client.close()
    assert out["returned_count"] > 0
    assert out["road_routing"]["state"] in {"available", "unavailable"}
    for record in out["directory"]:
        eta = record["road_eta"]
        if eta["status"] == "available":
            assert eta["engine"] == "osrm" and eta["duration_s"] >= 0 and eta["distance_m"] >= 0
        else:
            assert eta["reason"] in {"routing_unavailable", "routing_unavailable_skipped"}
    if out["road_routing"]["state"] == "available":
        assert any(r["road_eta"]["status"] == "available" for r in out["directory"])
