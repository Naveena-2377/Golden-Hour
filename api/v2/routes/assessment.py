"""POST /v2/assessment. Owner: M2.

Calls the approved rule service through the injected AssessmentService. No LLM diagnosis. Unanswered
questions stay unknown and come back as insufficient_information with the next question.
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from api.v2.dependencies import get_assessment_service
from api.v2.models import AssessmentRequest, AssessmentResponse

router = APIRouter(tags=["assessment"])


@router.post(
    "/v2/assessment",
    response_model=AssessmentResponse,
    operation_id="postAssessment",
    summary="Apply approved rules to observations",
    responses={409: {"description": "RULES_VERSION_MISMATCH"}, 422: {"description": "INVALID_REQUEST"}},
)
def post_assessment(
    body: AssessmentRequest,
    service: Annotated[Any, Depends(get_assessment_service)],
) -> dict:
    return service.evaluate(body.model_dump(mode="json"))
