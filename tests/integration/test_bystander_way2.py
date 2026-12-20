"""Scenario b: bystander to Way 2 (EMS advised, live navigation). Real release database and live OSRM.

Opt-in: skipped with an explicit reason when OSRM does not answer at OSRM_URL. Never passes silently.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from core_v2.geo import haversine_m
from tests.integration.support import (
    ORIGIN,
    TS,
    Clock,
    create_incident,
    dataset_destination,
    error_code,
    fix,
    nearest_release_hospital,
)

pytestmark = pytest.mark.live

PATIENT = "P1"


def test_way2_navigation_is_blocked_before_ems_advice_then_routes_on_osrm(make_real_app, release_db, osrm):
    clock = Clock()
    app, _ = make_real_app(clock=clock)
    client = TestClient(app)
    iid = create_incident(client)
    client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PATIENT, "age_group": "adult"})
    hospital = nearest_release_hospital(release_db)
    dataset_destination(client, iid, hospital["hospital_id"])  # destination confirmed, no EMS advice yet

    # Before EMS advice: refused with the reason named.
    early = client.post(f"/v2/incidents/{iid}/navigation/start", json={"fix": fix()})
    assert early.status_code == 409, early.text
    assert error_code(early) == "PRECONDITION_FAILED"
    assert early.json()["error"]["details"]["reasons"] == ["ems_advice_not_recorded"]
    assert client.get(f"/v2/incidents/{iid}").json()["navigation"] is None

    # EMS advice recorded: navigation now starts.
    advice = client.post(f"/v2/incidents/{iid}/ems-status", json={
        "transport_advice": {"advised_by": "EMS desk", "advised_at": TS}, "source": "user_reported"})
    assert advice.status_code == 200, advice.text
    started = client.post(f"/v2/incidents/{iid}/navigation/start", json={"fix": fix()})
    assert started.status_code == 200, started.text
    view = started.json()
    nav = view["navigation"]

    assert view["transport"]["path"] == "live_navigation"
    assert nav["transport_mode"] == "ems_directed"
    assert nav["state"] == "active" and nav["tracking"] is True
    assert nav["destination_authorized"] is False
    assert nav["destination_hospital_id"] == hospital["hospital_id"]

    # Route and ETA come from the live road router, never a straight line.
    route = nav["route"]
    assert nav["route_state"] == "fresh"
    assert route is not None and route["engine"] == "osrm"
    assert len(route["coordinates"]) >= 2
    straight = haversine_m(ORIGIN["lat"], ORIGIN["lon"], hospital["coordinates"]["lat"], hospital["coordinates"]["lon"])
    assert route["distance_m"] >= straight * 0.99, "a road distance cannot be shorter than the straight line"
    assert nav["eta"]["state"] == "available"
    assert nav["eta"]["duration_s"] == route["duration_s"] and nav["eta"]["duration_s"] > 0
    assert "not_ems_authorised" not in [w["code"] for w in nav["warnings"]]

    # Arrival stops tracking.
    clock.now = clock.now + timedelta(minutes=5)
    arrived = client.post(f"/v2/incidents/{iid}/navigation/arrive", json={})
    assert arrived.status_code == 200, arrived.text
    assert arrived.json()["navigation"]["tracking"] is False
    assert arrived.json()["navigation"]["arrived_at"] is not None
