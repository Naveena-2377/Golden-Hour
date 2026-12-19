"""POST /v2/navigation/route. Owner: M2.

The same call serves the first route and a reroute to the same destination. It never authorises transport.
Routing failures come back as ROUTING_UNAVAILABLE (503, retryable) from the core, mapped by api.v2.errors.
A route that is not from the road engine (engine other than osrm) always carries a warning that its
duration is not a road ETA.
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from api.v2.dependencies import get_navigation_service
from api.v2.models import NavigationRequest, NavigationRoute

router = APIRouter(tags=["navigation"])

NOT_ROAD_ETA_WARNING = "Not a road ETA: the duration is not from the road routing engine. Show the ETA as unavailable."


@router.post(
    "/v2/navigation/route",
    response_model=NavigationRoute,
    operation_id="postNavigationRoute",
    summary="Initial or recalculated route to the selected hospital",
    responses={
        404: {"description": "HOSPITAL_NOT_FOUND"},
        409: {"description": "DATASET_VERSION_MISMATCH"},
        422: {"description": "INVALID_REQUEST"},
        503: {"description": "ROUTING_UNAVAILABLE"},
    },
)
async def post_navigation_route(
    body: NavigationRequest,
    service: Annotated[Any, Depends(get_navigation_service)],
) -> dict:
    route = await service.get_route(body.model_dump(mode="json"))
    estimate = route.get("estimate") or {}
    if estimate.get("engine") != "osrm":
        warnings = list(route.get("warnings") or [])
        if NOT_ROAD_ETA_WARNING not in warnings:
            warnings.append(NOT_ROAD_ETA_WARNING)
        route = {**route, "warnings": warnings}
    return route
