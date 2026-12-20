"""Fixtures for the transport scenario tests (WS4).

Rules for this folder:
- The real statewide-001 release database is used when present. Otherwise the test is SKIPPED with that reason.
- Live road routing (OSRM at OSRM_URL, default http://127.0.0.1:5000) is opt-in. When it does not answer, the
  test is SKIPPED with that reason. It never passes silently and never falls back to a straight-line estimate.
- Incident state always lives in a tmp_path SQLite file. The clock is injected.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI

from api.v2 import install
from api.v2.config import V2Settings
from api.v2.incidents import IncidentService, IncidentStore
from tests.integration.support import (
    DATASET,
    OSRM_URL,
    RELEASE_DB,
    Clock,
    osrm_reachable,
)


@pytest.fixture
def release_db() -> Path:
    if RELEASE_DB is None:
        pytest.skip("real statewide-001 release database not present (data/out/golden-v2.db or "
                    "data/statewide/releases/statewide-001/tamil_nadu_hospitals.db); scenario skipped")
    return RELEASE_DB


@pytest.fixture
def osrm() -> str:
    if not osrm_reachable():
        pytest.skip(f"OSRM not reachable at {OSRM_URL}; live road routing scenario is opt-in and skipped")
    return OSRM_URL


@pytest.fixture
def make_real_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, release_db: Path) -> Callable[..., Any]:
    """Factory: a real-mode app on the release database with an incident store in tmp_path.

    Returns (app, clock). Pass overlay_path to enable the enrichment overlay. The REST limiter is raised so one
    scenario never trips the default burst.
    """
    monkeypatch.setenv("RATE_LIMIT_REST_BURST", "100000")
    monkeypatch.setenv("RATE_LIMIT_REST_PER_MINUTE", "100000")
    monkeypatch.setenv("OSRM_URL", OSRM_URL)

    def build(*, overlay_path: str | None = None, clock: Clock | None = None,
              store_name: str = "incidents.db") -> tuple[FastAPI, Clock]:
        app = FastAPI()
        settings = V2Settings(
            service_mode="real",
            demo_mode=False,
            database_url=f"sqlite:///{release_db.as_posix()}",
            osrm_url=OSRM_URL,
            dataset_version=DATASET,
            incident_db_path=str(tmp_path / store_name),
            hospital_overlay_path=overlay_path,
        )
        install(app, settings)
        services = app.state.v2_services
        counter = iter(range(1, 100_000))
        real_clock = clock or Clock()
        app.state.v2_incidents = IncidentService(
            IncidentStore(tmp_path / store_name),
            services=services,
            dataset_version=DATASET,
            is_mock=False,
            clock=real_clock,
            new_id=lambda: f"00000000-0000-4000-8000-{next(counter):012d}",
        )
        return app, real_clock

    return build
