"""Real navigation service: OSRM road geometry and estimate for one hospital. Prototype.

No turn-by-turn guidance is produced (maneuvers stay empty) and no content is invented. If routing is
unavailable, RoutingUnavailable propagates and the API returns the retryable unavailable error.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from core_v2.errors import DatasetVersionMismatch, RoutingUnavailable

ROAD_WARNING = "Road route from OSRM. Turn-by-turn guidance is not included in this build."


class RealNavigationService:
    def __init__(
        self, repo: Any, routing: Any, dataset_version: str, clock: Callable[[], str] | None = None
    ) -> None:
        self.repo, self.routing, self.dataset_version = repo, routing, dataset_version
        self.clock = clock or (lambda: datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))

    async def get_route(self, request: Mapping[str, Any]) -> dict[str, Any]:
        if request["dataset_version"] != self.dataset_version:
            raise DatasetVersionMismatch(
                f"release {request['dataset_version']} is not active",
                details={"active": self.dataset_version},
            )
        destination = self.repo.get(request["destination_hospital_id"], self.dataset_version)
        origin = request["origin"]
        road = self.routing.route(origin, destination)
        return {
            "route_id": f"RT-{uuid.uuid4().hex[:16]}",
            "destination_hospital_id": destination["hospital_id"],
            "geometry": {"type": "LineString", "coordinates": road["coordinates"]},
            "estimate": road["estimate"],
            "maneuvers": [],
            "generated_at": self.clock(),
            "warnings": [ROAD_WARNING],
        }


# ---- incident navigation (WS4) ----------------------------------------------------------------
# Route and ETA come only from the road routing client (OSRM). A failed or non-road result is never
# replaced by a straight-line estimate: the ETA is reported unavailable and the last cached route is kept
# with its own timestamp.

ROUTE_REFRESH_S = 30          # refresh the road estimate at least this often while tracking
DEVIATION_M = 75.0            # distance from the route polyline that counts as off-route
DEVIATION_DEBOUNCE_S = 10     # off-route for this long before a reroute to the same destination
STALE_GPS_S = 15              # a fix older than this is stale
LOW_ACCURACY_M = 50.0         # accuracy radius above this is low accuracy

_EARTH_M_PER_DEG_LAT = 110_574.0


def _point_segment_m(lat: float, lon: float, a: list[float], b: list[float]) -> float:
    """Distance in metres from a point to one segment. a and b are [lon, lat]. Local flat projection."""
    import math

    scale_x = _EARTH_M_PER_DEG_LAT * math.cos(math.radians(lat))
    px, py = (lon - a[0]) * scale_x, (lat - a[1]) * _EARTH_M_PER_DEG_LAT
    bx, by = (b[0] - a[0]) * scale_x, (b[1] - a[1]) * _EARTH_M_PER_DEG_LAT
    length_sq = bx * bx + by * by
    t = 0.0 if length_sq == 0 else max(0.0, min(1.0, (px * bx + py * by) / length_sq))
    dx, dy = px - t * bx, py - t * by
    return math.hypot(dx, dy)


def distance_to_route_m(lat: float, lon: float, coordinates: list[list[float]]) -> float:
    """Shortest distance from a fix to the route polyline ([lon, lat] pairs). Empty route is infinite."""
    if len(coordinates) < 2:
        return float("inf")
    return min(
        _point_segment_m(lat, lon, coordinates[i], coordinates[i + 1]) for i in range(len(coordinates) - 1)
    )


def _unavailable(reason: str) -> dict[str, Any]:
    return {"state": "unavailable", "reason": reason, "duration_s": None, "distance_m": None, "eta_at": None}


def resolve_route(
    routing: Any,
    origin: Mapping[str, float],
    destination: Mapping[str, Any],
    cached: Mapping[str, Any] | None,
    *,
    new_id: Callable[[], str] = lambda: uuid.uuid4().hex,
) -> dict[str, Any]:
    """Ask the road router for a route from origin to destination.

    Returns {"route": dict | None, "route_state": fresh|cached|none, "eta": dict}.
    On failure the cached route (if any) is returned with its own timestamp and the ETA is unavailable.
    """

    def fallback(reason: str) -> dict[str, Any]:
        if cached is None:
            return {"route": None, "route_state": "none", "eta": _unavailable(reason)}
        return {"route": dict(cached), "route_state": "cached", "eta": _unavailable(reason)}

    if routing is None:
        return fallback("routing_not_configured")
    if not hasattr(routing, "route"):
        return fallback("routing_geometry_unsupported")
    try:
        road = routing.route(dict(origin), dict(destination))
    except RoutingUnavailable:
        return fallback("routing_unavailable")
    estimate = road.get("estimate") or {}
    if estimate.get("engine") != "osrm":
        return fallback("not_road_estimate")
    route = {
        "route_id": f"RT-{new_id()[:16]}",
        "destination_hospital_id": destination["hospital_id"],
        "origin": {"lat": float(origin["lat"]), "lon": float(origin["lon"])},
        "coordinates": road["coordinates"],
        "distance_m": estimate["distance_m"],
        "duration_s": estimate["duration_s"],
        "eta_at": estimate["estimated_arrival_at"],
        "route_timestamp": estimate["calculated_at"],
        "engine": "osrm",
    }
    eta = {
        "state": "available",
        "reason": None,
        "duration_s": estimate["duration_s"],
        "distance_m": estimate["distance_m"],
        "eta_at": estimate["estimated_arrival_at"],
    }
    return {"route": route, "route_state": "fresh", "eta": eta}
