"""GET /v2/health. Owner: M2 (moved from api/v2/router.py, same response).

Dependency states only. 'configured' is not verified provider connectivity, and 'ready' is never reported
because no probe is run here.
"""
from __future__ import annotations

from fastapi import APIRouter, Request

from api.v2.dependencies import V2Services, get_services
from api.v2.enrichment import overlay_for_path
from api.v2.models import ApiError, HealthResponse

router = APIRouter(tags=["system"])


def health_payload(settings, services: V2Services) -> HealthResponse:
    """Dependency states. 'mock' is reported for mocks. 'ready' is never reported in M2-01 because
    no dependency is exercised by a health probe yet."""
    states = {
        "database": services.states.get("database", "not_configured"),
        "routing": services.states.get("routing", "not_configured"),
        "voice": services.states.get("voice", "not_configured"),
    }
    if getattr(settings, "service_mode", "mock") == "real":
        # Overlay state is reported in real mode only. 'configured' means set and readable, not verified.
        index = overlay_for_path(settings.hospital_overlay_path)
        states["overlay"] = index.state
        if index.state == "configured" and not index.usable_for(settings.dataset_version):
            states["overlay"] = "unavailable"  # built for another release
    if "unavailable" in states.values():
        status = "unavailable"
    elif "not_configured" in states.values():
        status = "degraded"
    else:
        status = "ok"
    return HealthResponse(
        status=status,
        api_version="2.0",
        dataset_version=settings.dataset_version if settings.is_mock else None,
        services=states,
    )


@router.get(
    "/v2/health",
    response_model=HealthResponse,
    response_model_exclude_unset=True,
    operation_id="getHealth",
    summary="Dependency readiness",
    responses={503: {"model": ApiError}},
)
def get_health(request: Request) -> HealthResponse:
    return health_payload(request.app.state.v2_settings, get_services(request))
