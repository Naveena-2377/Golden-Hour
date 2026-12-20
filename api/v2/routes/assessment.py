"""POST /v2/assessment and POST /v2/assessment/observations. Owner: M2 (routes), M1 (extraction).

POST /v2/assessment applies the approved rule service. No approved rule exists in this build, so in real
mode the route returns 503 with state not_configured and reason "approved assessment rule not available".
The LLM never produces a care profile, a triage category, a diagnosis or treatment text.

POST /v2/assessment/observations is the only real LLM use on the REST path. It turns a transcript into
observation PROPOSALS inside the controlled vocabulary. Every proposal has status "reported" and needs user
confirmation. It is hidden from the OpenAPI schema until contracts/v2/openapi.yaml documents it.
"""
from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from api.v2.dependencies import get_assessment_service, get_services
from api.v2.errors import ServiceNotConfigured
from api.v2.models import AssessmentRequest, AssessmentResponse
from core_v2.providers import AnthropicLLMExtractor, MockLLMExtractor
from core_v2.providers.base import ENABLE_REAL_LLM_ENV, ExtractionRequest, real_provider_enabled
from core_v2.providers.llm import to_domain_observation

router = APIRouter(tags=["assessment"])

APPROVED_RULE_REASON = "approved assessment rule not available"
_STABLE_ID = r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$"


def _care_rule_gate(request: Request) -> None:
    """Refuse before any input is processed when no approved rule is wired. Mock mode passes through."""
    if get_services(request).assessment is None:
        raise ServiceNotConfigured(
            "the care profile is not_configured: approved assessment rule not available in this build",
            details={"reason": APPROVED_RULE_REASON},
        )


class ObservationExtractionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    transcript: str = Field(min_length=1, max_length=4000)
    language: Literal["ta", "tanglish", "en"]
    patient_id: str = Field(pattern=_STABLE_ID)
    turn_id: str = Field(pattern=_STABLE_ID)
    incident_revision: int = Field(ge=0)


@router.post(
    "/v2/assessment",
    response_model=AssessmentResponse,
    operation_id="postAssessment",
    summary="Apply approved rules to observations",
    responses={409: {"description": "RULES_VERSION_MISMATCH"}, 422: {"description": "INVALID_REQUEST"}},
    dependencies=[Depends(_care_rule_gate)],
)
def post_assessment(
    body: AssessmentRequest,
    service: Annotated[Any, Depends(get_assessment_service)],
) -> dict:
    return service.evaluate(body.model_dump(mode="json"))


@router.post("/v2/assessment/observations", include_in_schema=False, summary="Propose observations from a transcript")
async def post_observation_proposals(body: ObservationExtractionRequest, request: Request) -> dict:
    settings = request.app.state.v2_settings
    if settings.is_mock:
        extractor: Any = MockLLMExtractor()
    else:
        if not real_provider_enabled(ENABLE_REAL_LLM_ENV):
            raise ServiceNotConfigured(
                "observation extraction is not_configured: ENABLE_REAL_LLM is false",
                details={"reason": "provider_disabled"},
            )
        extractor = AnthropicLLMExtractor()
    result = await extractor.extract(ExtractionRequest(
        transcript=body.transcript,
        language=body.language,
        patient_id=body.patient_id,
        turn_id=body.turn_id,
        incident_revision=body.incident_revision,
    ))
    return {
        "observations": [to_domain_observation(obs) for obs in result.observations],
        "state": "proposed",
        "requires_confirmation": True,
        "dropped_outside_vocabulary": result.dropped,
    }
