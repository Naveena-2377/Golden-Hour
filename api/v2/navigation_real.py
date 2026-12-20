"""Real navigation service: OSRM road geometry and estimate for one hospital. Prototype / demo.

No turn-by-turn guidance is produced (maneuvers stay empty) and no content is invented. If routing is
unavailable, RoutingUnavailable propagates and the API returns the retryable unavailable error.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from core_v2.errors import DatasetVersionMismatch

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
