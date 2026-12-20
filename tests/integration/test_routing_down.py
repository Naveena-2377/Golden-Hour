"""Scenario d: routing down. Deterministic, no network, no release database.

The road router is an injected stand-in that can go down. The contract under test: when OSRM fails, the ETA is
reported unavailable with a reason, the last cached route keeps its own timestamp, and no straight-line estimate
is ever shown.
"""

from __future__ import annotations

from datetime import timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.v2 import install
from api.v2.config import V2Settings
from api.v2.incidents import IncidentService, IncidentStore
from core_v2.errors import RoutingUnavailable
from tests.integration.support import T0, TS, Clock, create_incident, fix, iso

DATASET = "statewide-001"
HOSPITAL = "SYN-H-A"  # in the synthetic mock repository, the same id the incident tests use


class SwitchableRouting:
    """Same interface as OsrmRoutingClient.route(). It answers like OSRM until told to go down."""

    def __init__(self) -> None:
        self.down = False
        self.stamp = iso(T0)
        self.calls = 0

    def route(self, origin, destination):
        self.calls += 1
        if self.down:
            raise RoutingUnavailable("OSRM is not reachable")
        dest = destination["coordinates"]
        return {
            "estimate": {"duration_s": 540, "distance_m": 7200, "calculated_at": self.stamp,
                         "estimated_arrival_at": self.stamp, "engine": "osrm", "traffic_aware": False},
            "coordinates": [[origin["lon"], origin["lat"]], [dest["lon"], dest["lat"]]],
        }


def _app(tmp_path, clock: Clock, routing: SwitchableRouting) -> FastAPI:
    app = FastAPI()
    install(app, V2Settings(service_mode="mock", demo_mode=True, dataset_version=DATASET,
                            incident_db_path=str(tmp_path / "incidents.db")))
    services = app.state.v2_services
    services.routing = routing
    counter = iter(range(1, 10_000))
    app.state.v2_incidents = IncidentService(
        IncidentStore(tmp_path / "incidents.db"), services=services, dataset_version=DATASET,
        is_mock=True, clock=clock, new_id=lambda: f"00000000-0000-4000-8000-{next(counter):012d}")
    return app


def _start(client: TestClient, iid: str, captured: str = TS):
    return client.post(f"/v2/incidents/{iid}/navigation/self-transport/start", json={
        "fix": fix(captured=captured), "hospital_id": HOSPITAL, "selection": "dataset_hospital"})


def test_cached_route_keeps_its_timestamp_and_eta_is_unavailable_when_routing_goes_down(tmp_path):
    clock, routing = Clock(), SwitchableRouting()
    client = TestClient(_app(tmp_path, clock, routing))
    iid = create_incident(client)

    started = _start(client, iid)
    assert started.status_code == 200, started.text
    cached = started.json()["navigation"]["route"]
    cached_timestamp = cached["route_timestamp"]
    assert started.json()["navigation"]["route_state"] == "fresh"
    assert started.json()["navigation"]["eta"]["state"] == "available"

    # OSRM goes down. The next route refresh (30 s later) fails and the cache is kept.
    routing.down = True
    routing.stamp = iso(T0 + timedelta(seconds=40))
    clock.now = T0 + timedelta(seconds=40)
    update = client.post(f"/v2/incidents/{iid}/navigation/update", json={
        "fix": fix(captured=iso(clock.now))})
    assert update.status_code == 200, update.text
    nav = update.json()["navigation"]

    assert nav["route_state"] == "cached"
    assert nav["route"]["route_timestamp"] == cached_timestamp  # the cached route keeps its own time
    assert nav["route"]["coordinates"] == cached["coordinates"]
    assert nav["eta"]["state"] == "unavailable"
    assert nav["eta"]["reason"] == "routing_unavailable"
    assert nav["eta"]["duration_s"] is None and nav["eta"]["distance_m"] is None and nav["eta"]["eta_at"] is None
    codes = [w["code"] for w in nav["warnings"]]
    assert "routing_unavailable" in codes and "not_ems_authorised" in codes
    assert routing.calls >= 2  # the refresh was attempted, not skipped

    # The same state reaches the handover view: ETA unavailable, never a straight-line value.
    handover = client.get(f"/v2/incidents/{iid}/handover").json()
    assert handover["facts"]["road_estimate"]["state"] == "unavailable"
    assert "Road ETA unavailable." in handover["facts"]["uncertainties"]


def test_start_while_routing_is_down_has_no_route_and_no_eta(tmp_path):
    clock, routing = Clock(), SwitchableRouting()
    routing.down = True
    client = TestClient(_app(tmp_path, clock, routing))
    iid = create_incident(client)

    response = _start(client, iid)
    assert response.status_code == 200, response.text
    nav = response.json()["navigation"]
    assert nav["route"] is None and nav["route_state"] == "none"
    assert nav["eta"]["state"] == "unavailable" and nav["eta"]["reason"] == "routing_unavailable"
    assert nav["eta"]["duration_s"] is None
    assert nav["transport_mode"] == "self_transport" and nav["source"] == "user_directed"


def test_routing_recovers_and_the_eta_returns_with_a_fresh_timestamp(tmp_path):
    clock, routing = Clock(), SwitchableRouting()
    client = TestClient(_app(tmp_path, clock, routing))
    iid = create_incident(client)
    _start(client, iid)

    routing.down = True
    clock.now = T0 + timedelta(seconds=40)
    down = client.post(f"/v2/incidents/{iid}/navigation/update", json={"fix": fix(captured=iso(clock.now))})
    assert down.json()["navigation"]["eta"]["state"] == "unavailable"

    routing.down = False
    routing.stamp = iso(clock.now)
    clock.now = T0 + timedelta(seconds=80)
    routing.stamp = iso(clock.now)
    back = client.post(f"/v2/incidents/{iid}/navigation/update", json={"fix": fix(captured=iso(clock.now))})
    nav = back.json()["navigation"]
    assert nav["route_state"] == "fresh"
    assert nav["eta"]["state"] == "available" and nav["eta"]["duration_s"] == 540
    assert nav["route"]["route_timestamp"] == iso(clock.now)
