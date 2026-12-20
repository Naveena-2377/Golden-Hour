"""Helpers for the transport scenario tests (WS4). Importable by the scenario files; no fixtures here.

The real release database is used only when present. OSRM is opt-in (see conftest.py).
"""

from __future__ import annotations

import os
import sqlite3
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

from api.v2.config import REPO_ROOT
from api.v2.referral_engine import load_rules_version
from api.v2.repository import SqliteHospitalRepository
from core_v2.geo import haversine_m

DATASET = "statewide-001"
OSRM_URL = (os.environ.get("OSRM_URL") or "http://127.0.0.1:5000").strip().rstrip("/")
ORIGIN = {"lat": 13.0827, "lon": 80.2707}  # Chennai
T0 = datetime(2026, 12, 20, 10, 0, 0, tzinfo=UTC)
TS = "2026-12-20T10:00:00Z"
RELEASE_CANDIDATES = (
    REPO_ROOT / "data" / "out" / "golden-v2.db",
    REPO_ROOT / "data" / "statewide" / "releases" / DATASET / "tamil_nadu_hospitals.db",
)


def iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _find_release() -> Path | None:
    for path in RELEASE_CANDIDATES:
        if not path.is_file():
            continue
        try:
            if SqliteHospitalRepository(path).active_dataset_version() == DATASET:
                return path
        except (RuntimeError, sqlite3.Error, OSError, ValueError):  # not a v2 release database: keep looking
            continue
    return None


RELEASE_DB = _find_release()


@lru_cache(maxsize=1)
def osrm_reachable() -> bool:
    url = f"{OSRM_URL}/route/v1/driving/80.2707,13.0827;80.2600,13.0500"
    try:
        response = httpx.get(url, params={"overview": "false"}, timeout=3.0)
        return response.status_code == 200 and response.json().get("code") == "Ok"
    except (httpx.HTTPError, ValueError):
        return False


class Clock:
    def __init__(self, now: datetime = T0) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def fix(captured: str = TS, accuracy: float | None = 10.0, lat: float = ORIGIN["lat"],
        lon: float = ORIGIN["lon"]) -> dict[str, Any]:
    return {"lat": lat, "lon": lon, "accuracy_m": accuracy, "captured_at": captured, "source": "gps"}


def error_code(response) -> str:
    return response.json()["error"]["code"]


def nearest_release_hospital(db: Path, origin: dict[str, float] = ORIGIN) -> dict[str, Any]:
    """The release hospital closest to origin (straight-line, used only to pick a fixture destination)."""
    rows = SqliteHospitalRepository(db).search(origin, {"max_distance_m": 50_000, "dataset_version": DATASET})
    assert rows, "the release has no hospital within 50 km of the origin"
    return min(rows, key=lambda h: haversine_m(origin["lat"], origin["lon"],
                                               h["coordinates"]["lat"], h["coordinates"]["lon"]))


def create_incident(client: TestClient, *, language: str = "en") -> str:
    body = {
        "dataset_version": DATASET,
        "rules_version": load_rules_version(),
        "contact_status": "with_patient",
        "language": language,
        "reporter_contact": "+91 90000 00000",
        "original_location": {"source": "gps", "lat": ORIGIN["lat"], "lon": ORIGIN["lon"], "accuracy_m": 10.0,
                              "captured_at": TS},
    }
    response = client.post("/v2/incidents", json=body)
    assert response.status_code == 201, response.text
    return response.json()["incident_id"]


def audit_rows(db_path: Path, incident_id: str) -> list[tuple]:
    conn = sqlite3.connect(db_path)
    try:
        return list(conn.execute(
            "SELECT seq, incident_revision, kind, payload_json, recorded_at FROM audit_events "
            "WHERE incident_id = ? ORDER BY seq", (incident_id,)))
    finally:
        conn.close()


def dataset_destination(client: TestClient, incident_id: str, hospital_id: str) -> dict[str, Any]:
    """A destination chosen by a recorded professional instruction (no referral candidate required)."""
    instruction = {"given_by": "Responding clinician (recorded)", "role": "professional",
                   "source": "user_reported", "given_at": TS}
    response = client.post(f"/v2/incidents/{incident_id}/destination",
                           json={"hospital_id": hospital_id, "selection": "instructed_override",
                                 "instruction": instruction})
    assert response.status_code == 200, response.text
    return response.json()
