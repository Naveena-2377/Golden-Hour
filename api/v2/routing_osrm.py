"""Real road routing through OSRM. Prototype / demo.

Implements the core_v2 routing contract (estimate(origin, destination) -> wire dict). The result is a
road estimate from the OSRM car profile, labelled engine="osrm". It is never a straight-line estimate.
When OSRM is unreachable, times out, returns an error, or finds no road route, the client raises
RoutingUnavailable. Callers must present that as unavailable. They must not substitute a value.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from core_v2.errors import RoutingUnavailable

DEFAULT_TIMEOUT_S = 5.0
MAX_ROUTE_SECONDS = 6 * 3600  # guard against implausible responses


class OsrmRoutingClient:
    def __init__(
        self,
        base_url: str,
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.Client(timeout=timeout_s, transport=transport)

    def __repr__(self) -> str:
        return f"OsrmRoutingClient(base_url={self.base_url!r})"

    def close(self) -> None:
        self._client.close()

    def estimate(
        self, origin: Mapping[str, float], destination: Mapping[str, Any]
    ) -> dict[str, Any]:
        route = self._route(origin, destination, geometry=False)
        return self._estimate_wire(route, destination)

    def route(self, origin: Mapping[str, float], destination: Mapping[str, Any]) -> dict[str, Any]:
        """Estimate plus the OSRM road geometry as [[lon, lat], ...]. Never a straight line."""
        route = self._route(origin, destination, geometry=True)
        coords = [[float(x), float(y)] for x, y in route.get("geometry", {}).get("coordinates", [])]
        if len(coords) < 2:
            raise RoutingUnavailable("OSRM returned no road geometry")
        return {"estimate": self._estimate_wire(route, destination), "coordinates": coords}

    def _route(
        self, origin: Mapping[str, float], destination: Mapping[str, Any], *, geometry: bool
    ) -> dict[str, Any]:
        hospital_id = destination.get("hospital_id", "")
        coords = destination.get("coordinates")
        if not coords:
            raise RoutingUnavailable(f"{hospital_id} has no usable coordinates for routing")
        url = (
            f"{self.base_url}/route/v1/driving/"
            f"{origin['lon']},{origin['lat']};{coords['lon']},{coords['lat']}"
        )
        params = (
            {"overview": "full", "geometries": "geojson"} if geometry else {"overview": "false"}
        )
        try:
            response = self._client.get(url, params=params)
        except httpx.HTTPError as exc:
            raise RoutingUnavailable("OSRM is not reachable") from exc
        if response.status_code != 200:
            raise RoutingUnavailable(f"OSRM returned HTTP {response.status_code}")
        try:
            body = response.json()
        except ValueError as exc:
            raise RoutingUnavailable("OSRM returned a non-JSON response") from exc
        if body.get("code") != "Ok" or not body.get("routes"):
            raise RoutingUnavailable(
                f"no road route to {hospital_id} ({body.get('code', 'unknown')})"
            )
        route = body["routes"][0]
        distance = float(route["distance"])
        duration = float(route["duration"])
        if duration < 0 or duration > MAX_ROUTE_SECONDS or distance < 0:
            raise RoutingUnavailable("OSRM returned an implausible route")
        route["_distance"], route["_duration"] = distance, duration
        return route

    @staticmethod
    def _estimate_wire(route: Mapping[str, Any], destination: Mapping[str, Any]) -> dict[str, Any]:
        distance, duration = route["_distance"], route["_duration"]
        now = datetime.now(UTC).replace(microsecond=0)
        return {
            "duration_s": round(duration),
            "distance_m": round(distance),
            "calculated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "estimated_arrival_at": (now + timedelta(seconds=round(duration))).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            "engine": "osrm",
            "traffic_aware": False,
        }
