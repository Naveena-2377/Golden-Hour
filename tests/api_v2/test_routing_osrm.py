"""OSRM routing client and real navigation service. Synthetic OSRM responses only (httpx.MockTransport)."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from api.v2.navigation_real import ROAD_WARNING, RealNavigationService
from api.v2.routing_osrm import OsrmRoutingClient
from core_v2.errors import DatasetVersionMismatch, RoutingUnavailable

ORIGIN = {"lat": 9.0, "lon": 78.0}
DEST = {"hospital_id": "H-SYN-1", "coordinates": {"lat": 8.5, "lon": 77.5}}


def client_with(handler) -> OsrmRoutingClient:
    return OsrmRoutingClient("http://osrm.test", transport=httpx.MockTransport(handler))


def ok_route(_request: httpx.Request) -> httpx.Response:
    body = {
        "code": "Ok",
        "routes": [
            {
                "distance": 1234.4,
                "duration": 321.6,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[78.0, 9.0], [77.9, 8.8], [77.5, 8.5]],
                },
            }
        ],
    }
    return httpx.Response(200, json=body)


def test_estimate_is_labelled_osrm_and_uses_road_numbers():
    estimate = client_with(ok_route).estimate(ORIGIN, DEST)
    assert estimate["engine"] == "osrm"
    assert estimate["distance_m"] == 1234
    assert estimate["duration_s"] == 322
    assert estimate["traffic_aware"] is False


def test_request_uses_lon_lat_order_and_car_profile():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return ok_route(request)

    client_with(handler).estimate(ORIGIN, DEST)
    assert "/route/v1/driving/78.0,9.0;77.5,8.5" in seen["url"]


def test_unreachable_osrm_is_routing_unavailable_not_a_straight_line():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(RoutingUnavailable):
        client_with(handler).estimate(ORIGIN, DEST)


def test_timeout_is_routing_unavailable():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(RoutingUnavailable):
        client_with(handler).estimate(ORIGIN, DEST)


@pytest.mark.parametrize("status", [500, 503])
def test_http_error_is_routing_unavailable(status):
    with pytest.raises(RoutingUnavailable):
        client_with(lambda r: httpx.Response(status)).estimate(ORIGIN, DEST)


def test_no_route_is_routing_unavailable():
    handler = lambda r: httpx.Response(200, json={"code": "NoRoute", "routes": []})
    with pytest.raises(RoutingUnavailable, match="no road route"):
        client_with(handler).estimate(ORIGIN, DEST)


def test_non_json_is_routing_unavailable():
    with pytest.raises(RoutingUnavailable):
        client_with(lambda r: httpx.Response(200, text="<html>")).estimate(ORIGIN, DEST)


def test_missing_destination_coordinates_is_routing_unavailable():
    with pytest.raises(RoutingUnavailable, match="coordinates"):
        client_with(ok_route).estimate(ORIGIN, {"hospital_id": "H-SYN-2", "coordinates": None})


def test_route_returns_road_geometry_from_osrm():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["params"] = dict(request.url.params)
        return ok_route(request)

    result = client_with(handler).route(ORIGIN, DEST)
    assert seen["params"]["geometries"] == "geojson"
    assert result["coordinates"] == [[78.0, 9.0], [77.9, 8.8], [77.5, 8.5]]
    assert result["estimate"]["engine"] == "osrm"


def test_route_without_geometry_is_unavailable():
    handler = lambda r: httpx.Response(
        200,
        json={
            "code": "Ok",
            "routes": [{"distance": 10, "duration": 5, "geometry": {"coordinates": []}}],
        },
    )
    with pytest.raises(RoutingUnavailable, match="geometry"):
        client_with(handler).route(ORIGIN, DEST)


class _FakeRepo:
    def get(self, hospital_id, dataset_version=None):
        return {"hospital_id": hospital_id, "coordinates": DEST["coordinates"]}


class _FakeRouting:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    def route(self, origin, destination):
        if self.error is not None:
            raise self.error
        return {
            "estimate": {
                "engine": "osrm",
                "distance_m": 10,
                "duration_s": 5,
                "traffic_aware": False,
                "calculated_at": "2026-12-20T00:00:00Z",
                "estimated_arrival_at": "2026-12-20T00:00:05Z",
            },
            "coordinates": [[78.0, 9.0], [77.5, 8.5]],
        }


def _navigate(service, **overrides):
    request = {
        "dataset_version": "statewide-001",
        "destination_hospital_id": "H-SYN-1",
        "origin": ORIGIN,
    }
    request.update(overrides)
    return asyncio.run(service.get_route(request))


def test_real_navigation_returns_osrm_geometry_without_mock_warning():
    service = RealNavigationService(
        _FakeRepo(), _FakeRouting(), "statewide-001", clock=lambda: "2026-12-20T00:00:00Z"
    )
    body = _navigate(service)
    assert body["geometry"]["coordinates"] == [[78.0, 9.0], [77.5, 8.5]]
    assert body["estimate"]["engine"] == "osrm"
    assert body["warnings"] == [ROAD_WARNING]
    assert "MOCK" not in json.dumps(body)
    assert body["maneuvers"] == []


def test_real_navigation_propagates_routing_unavailable():
    service = RealNavigationService(
        _FakeRepo(), _FakeRouting(RoutingUnavailable("OSRM is not reachable")), "statewide-001"
    )
    with pytest.raises(RoutingUnavailable):
        _navigate(service)


def test_real_navigation_rejects_other_dataset_version():
    service = RealNavigationService(_FakeRepo(), _FakeRouting(), "statewide-001")
    with pytest.raises(DatasetVersionMismatch):
        _navigate(service, dataset_version="demo-999")
