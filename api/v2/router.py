"""/v2 router. Owner: M2.

Implemented here (M2-01): GET /v2/health.

Not yet implemented, owned by another M2 work package. Add them to this router (or an included one)
with the operationIds from contracts/v2/openapi.yaml:
  GET  /v2/dataset/manifest            getDatasetManifest       (dataset)
  GET  /v2/assets/{version}/{filename} getAsset                 (dataset)
  POST /v2/hospitals/nearby            postNearbyHospitals      (hospitals)
  GET  /v2/hospitals/{hospital_id}     getHospital              (hospitals)
  POST /v2/assessment                  postAssessment           (assessment)
  POST /v2/referrals/evaluate          postReferralEvaluate     (referrals)
  POST /v2/navigation/route            postNavigationRoute      (navigation)
  POST /v2/guidance                    postGuidance             (guidance)
  GET  /v2/ws/voice                    connectVoice             (voice WebSocket, not in this router)
"""
from __future__ import annotations

from fastapi import APIRouter, Request

from api.v2.dependencies import V2Services, get_services
from api.v2.models import ApiError, HealthResponse

router = APIRouter(prefix="/v2", tags=["system"])


def health_payload(settings, services: V2Services) -> HealthResponse:
    """Dependency states. 'mock' is reported for mocks. 'ready' is never reported in M2-01 because
    no dependency is exercised by a health probe yet."""
    states = {
        "database": services.states.get("database", "not_configured"),
        "routing": services.states.get("routing", "not_configured"),
        "voice": services.states.get("voice", "not_configured"),
    }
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
    "/health",
    response_model=HealthResponse,
    operation_id="getHealth",
    summary="Dependency readiness",
    responses={503: {"model": ApiError}},
)
def get_health(request: Request) -> HealthResponse:
    return health_payload(request.app.state.v2_settings, get_services(request))
