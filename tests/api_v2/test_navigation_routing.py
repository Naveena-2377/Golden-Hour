"""Road-only route resolution for incident navigation (WS4), plus an opt-in live OSRM check.

The unit tests use synthetic routers. The live test runs only when OSRM answers at OSRM_URL (default
http://127.0.0.1:5000). When it does not answer, the test is SKIPPED with that reason, so it never passes silently.
"""

from __future__ import annotations

import math
import os

import httpx
import pytest

from api.v2.navigation_real import DEVIATION_M, distance_to_route_m, resolve_route
from api.v2.routing_osrm import OsrmRoutingClient
from core_v2.errors import RoutingUnavailable
from core_v2.geo import haversine_m

ORIGIN = {"lat": 9.0, "lon": 78.0}
DEST = {"hospital_id": "SYN-H-1", "coordinates": {"lat": 8.5, "lon": 77.5}}
OSRM_URL = (os.environ.get("OSRM_URL") or "http://127.0.0.1:5000").strip().rstrip("/")


class Router:
    def __init__(self, *, down: bool = False, engine: str = "osrm") -> None:
        self.down, self.engine, self.calls = down, engine, 0

    def route(self, origin, destination):
        self.calls += 1
        if self.down:
            raise RoutingUnavailable("OSRM is not reachable")
        return {
            "estimate": {"duration_s": 321, "distance_m": 1234, "calculated_at": f"2026-12-20T10:0{self.calls}:00Z",
                         "estimated_arrival_at": "2026-12-20T10:10:00Z", "engine": self.engine,
                         "traffic_aware": False},
            "coordinates": [[78.0, 9.0], [77.5, 8.5]],
        }


def test_resolve_route_fresh_when_osrm_answers():
    result = resolve_route(Router(), ORIGIN, DEST, None, new_id=lambda: "a" * 32)
    assert result["route_state"] == "fresh"
    assert result["eta"]["state"] == "available" and result["eta"]["duration_s"] == 321
    assert result["route"]["route_timestamp"].startswith("2026-12-20T10:01")


def test_resolve_route_keeps_cached_route_with_its_timestamp_when_down():
    first = resolve_route(Router(), ORIGIN, DEST, None)
    down = resolve_route(Router(down=True), ORIGIN, DEST, first["route"])
    assert down["route_state"] == "cached"
    assert down["route"]["route_timestamp"] == first["route"]["route_timestamp"]
    assert down["eta"] == {"state": "unavailable", "reason": "routing_unavailable", "duration_s": None,
                           "distance_m": None, "eta_at": None}


def test_resolve_route_with_no_cache_and_no_router_is_explicit():
    none = resolve_route(None, ORIGIN, DEST, None)
    assert none["route"] is None and none["route_state"] == "none"
    assert none["eta"]["reason"] == "routing_not_configured"


def test_non_road_estimate_is_never_used_as_an_eta():
    result = resolve_route(Router(engine="mock"), ORIGIN, DEST, None)
    assert result["route"] is None
    assert result["eta"]["state"] == "unavailable"
    assert result["eta"]["reason"] == "not_road_estimate"


def test_distance_to_route_is_zero_on_the_line_and_large_off_it():
    line = [[78.0, 9.0], [78.0, 8.0]]  # [lon, lat] pairs, north to south
    assert distance_to_route_m(8.5, 78.0, line) == pytest.approx(0.0, abs=1e-6)
    off = distance_to_route_m(8.5, 78.1, line)  # 0.1 degree east, about 11 km
    assert off > DEVIATION_M * 10
    assert distance_to_route_m(8.5, 78.0, [[78.0, 9.0]]) == math.inf


def test_osrm_client_failure_maps_to_routing_unavailable_for_the_planner():
    def handler(_request):
        return httpx.Response(503, json={})

    client = OsrmRoutingClient("http://osrm.test", transport=httpx.MockTransport(handler))
    result = resolve_route(client, ORIGIN, DEST, None)
    assert result["route"] is None and result["eta"]["reason"] == "routing_unavailable"


def _osrm_reachable() -> bool:
    try:
        response = httpx.get(f"{OSRM_URL}/route/v1/driving/78.1198,9.9252;77.7567,8.7139",
                             params={"overview": "false"}, timeout=3)
    except httpx.HTTPError:
        return False
    return response.status_code == 200


@pytest.mark.skipif(not _osrm_reachable(),
                    reason=f"live OSRM not reachable at OSRM_URL ({OSRM_URL}); start OSRM to run this check")
def test_live_osrm_madurai_to_tirunelveli_is_a_road_estimate():
    client = OsrmRoutingClient(OSRM_URL)
    try:
        origin = {"lat": 9.9252, "lon": 78.1198}
        destination = {"hospital_id": "LIVE-CHECK", "coordinates": {"lat": 8.7139, "lon": 77.7567}}
        result = resolve_route(client, origin, destination, None)
    finally:
        client.close()
    assert result["route_state"] == "fresh", result
    assert result["eta"]["state"] == "available"
    straight = haversine_m(origin["lat"], origin["lon"], 8.7139, 77.7567)
    assert result["route"]["distance_m"] > straight  # a road route is longer than the straight line
    assert len(result["route"]["coordinates"]) >= 2
