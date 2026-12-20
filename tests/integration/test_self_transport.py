"""Scenario c: self-transport (no ambulance). Real release database and live OSRM.

Covers: start without EMS advice, user-directed labelling (never ems_confirmed), tracking warnings (low accuracy,
stale fix), deviation reroute to the same destination after debounce, refusals while the trip runs, append-only
audit, and arrival.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from api.v2.navigation_real import DEVIATION_M, distance_to_route_m
from tests.integration.support import (
    ORIGIN,
    T0,
    TS,
    Clock,
    audit_rows,
    create_incident,
    error_code,
    fix,
    iso,
    nearest_release_hospital,
)

pytestmark = pytest.mark.live


def _off_route_fix(route_coords: list, captured: str, base_lat: float, base_lon: float) -> dict:
    """A fix clearly away from the road polyline (more than DEVIATION_M), chosen from the real route."""
    for dlat, dlon in ((0.01, 0.0), (-0.01, 0.0), (0.0, 0.01), (0.0, -0.01), (0.02, 0.02)):
        lat, lon = base_lat + dlat, base_lon + dlon
        if distance_to_route_m(lat, lon, route_coords) > DEVIATION_M * 2:
            return fix(captured=captured, accuracy=10.0, lat=lat, lon=lon)
    pytest.skip("could not place a fix clearly off the real route; deviation scenario skipped")


def test_self_transport_start_track_deviate_and_arrive(make_real_app, release_db, osrm, tmp_path):
    clock = Clock()
    app, _ = make_real_app(clock=clock)
    client = TestClient(app)
    iid = create_incident(client)
    hospital = nearest_release_hospital(release_db)
    hid = hospital["hospital_id"]

    # Self-transport needs no EMS advice. A release hospital is an explicit, user-directed choice.
    blocked_candidate = client.post(f"/v2/incidents/{iid}/navigation/self-transport/start", json={
        "fix": fix(), "hospital_id": hid, "selection": "candidate"})
    assert blocked_candidate.status_code == 422, blocked_candidate.text  # not in any referral result
    assert error_code(blocked_candidate) == "INVALID_REQUEST"

    started = client.post(f"/v2/incidents/{iid}/navigation/self-transport/start", json={
        "fix": fix(), "hospital_id": hid, "selection": "dataset_hospital"})
    assert started.status_code == 200, started.text
    view = started.json()
    nav = view["navigation"]

    assert view["transport"]["path"] == "self_transport"
    assert view["transport"]["transport_advice"] is None
    assert nav["transport_mode"] == "self_transport"
    assert nav["source"] == "user_directed"
    assert nav["source"] != "ems_confirmed"
    assert nav["destination_authorized"] is False
    assert nav["destination_hospital_id"] == hid
    assert "not_ems_authorised" in [w["code"] for w in nav["warnings"]]
    warning = next(w for w in nav["warnings"] if w["code"] == "not_ems_authorised")
    assert "not authorised by EMS" in warning["message"]
    assert view["destination"]["selection"] == "dataset_hospital"
    assert view["instructions"][-1]["source"] == "user_directed"
    assert view["instructions"][-1]["role"] == "bystander"

    assert nav["route_state"] == "fresh" and nav["route"]["engine"] == "osrm"
    assert nav["eta"]["state"] == "available" and nav["eta"]["duration_s"] > 0
    original_route_ts = nav["route"]["route_timestamp"]

    # While the trip runs: ambulance status and destination changes are refused.
    assert client.post(f"/v2/incidents/{iid}/ems-status",
                       json={"status": "on_the_way", "source": "user_reported"}).status_code == 409
    other = nearest_release_hospital(release_db, {"lat": hospital["coordinates"]["lat"] + 0.2,
                                                  "lon": hospital["coordinates"]["lon"]})
    changed = client.post(f"/v2/incidents/{iid}/destination", json={
        "hospital_id": other["hospital_id"], "selection": "instructed_override",
        "instruction": {"given_by": "EMS control 7", "role": "ems", "source": "ems_confirmed", "given_at": TS}})
    assert changed.status_code == 409
    assert "self_transport_destination_fixed" in changed.json()["error"]["details"]["reasons"]

    # Low accuracy warning on a fix with a 80 m radius.
    clock.now = T0 + timedelta(seconds=2)
    low = client.post(f"/v2/incidents/{iid}/navigation/update", json={
        "fix": fix(captured=iso(clock.now), accuracy=80.0)}).json()["navigation"]
    assert "low_accuracy" in [w["code"] for w in low["warnings"]]

    # Stale fix: the last fix is older than 15 seconds at the current time.
    clock.now = T0 + timedelta(seconds=40)
    stale = client.post(f"/v2/incidents/{iid}/navigation/update", json={
        "fix": fix(captured=iso(T0 + timedelta(seconds=10)), accuracy=10.0)}).json()["navigation"]
    assert "stale_gps" in [w["code"] for w in stale["warnings"]]
    for warning in stale["warnings"]:
        assert warning["still_works"]

    # Deviation: no reroute inside the debounce window, reroute to the SAME destination after it.
    route_coords = stale["route"]["coordinates"]
    off = _off_route_fix(route_coords, iso(T0 + timedelta(seconds=41)), ORIGIN["lat"], ORIGIN["lon"])
    clock.now = T0 + timedelta(seconds=41)
    first = client.post(f"/v2/incidents/{iid}/navigation/update", json={"fix": off}).json()["navigation"]
    assert first["off_route"] is True and first["reroute_count"] == 0

    clock.now = T0 + timedelta(seconds=53)
    off_later = dict(off, captured_at=iso(clock.now))
    second = client.post(f"/v2/incidents/{iid}/navigation/update", json={"fix": off_later}).json()["navigation"]
    assert second["reroute_count"] == 1
    assert second["destination_hospital_id"] == hid
    assert second["route"]["destination_hospital_id"] == hid
    assert second["route"]["route_timestamp"] >= original_route_ts

    # Arrival stops tracking and records the time. Later fixes are refused.
    clock.now = T0 + timedelta(minutes=12)
    arrived = client.post(f"/v2/incidents/{iid}/navigation/arrive", json={"fix": fix(captured=iso(clock.now))})
    assert arrived.status_code == 200, arrived.text
    final = arrived.json()["navigation"]
    assert final["state"] == "arrived" and final["tracking"] is False
    assert final["arrived_at"] == iso(clock.now)
    refused = client.post(f"/v2/incidents/{iid}/navigation/update", json={"fix": fix()})
    assert refused.status_code == 409
    assert "navigation_not_active" in refused.json()["error"]["details"]["reasons"]

    # Append-only audit: earlier rows never change while the trip runs.
    db = tmp_path / "incidents.db"
    rows = audit_rows(db, iid)
    kinds = [r[2] for r in rows]
    assert kinds[0] == "created" and "self_transport_started" in kinds
    assert kinds.count("navigation_updated") >= 3 and kinds[-1] == "arrived"
    seqs = [r[0] for r in rows]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    client.post(f"/v2/incidents/{iid}/navigation/update", json={"fix": fix()})  # refused: no new row
    assert audit_rows(db, iid)[: len(rows)] == rows


def test_self_transport_is_refused_when_an_ambulance_is_already_on_the_way(make_real_app, release_db, osrm):
    app, _ = make_real_app()
    client = TestClient(app)
    iid = create_incident(client)
    client.post(f"/v2/incidents/{iid}/ems-status", json={"status": "on_the_way", "source": "user_reported"})
    response = client.post(f"/v2/incidents/{iid}/navigation/self-transport/start", json={
        "fix": fix(), "hospital_id": nearest_release_hospital(release_db)["hospital_id"],
        "selection": "dataset_hospital"})
    assert response.status_code == 409
    assert "ambulance_path_in_use" in response.json()["error"]["details"]["reasons"]


def test_self_transport_unknown_release_hospital_is_404(make_real_app, osrm):
    app, _ = make_real_app()
    client = TestClient(app)
    iid = create_incident(client)
    response = client.post(f"/v2/incidents/{iid}/navigation/self-transport/start", json={
        "fix": fix(), "hospital_id": "NO-SUCH-HOSPITAL", "selection": "dataset_hospital"})
    assert response.status_code == 404
    assert error_code(response) == "HOSPITAL_NOT_FOUND"
