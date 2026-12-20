"""POST /v2/referrals/evaluate. Owner: M2.

The client sends the patient, origin and optional care_requirements (the caller's explicit choice from the
capability vocabulary, requirements_source "user_selected"). Requirements are never inferred from observations.
Client-side required_capabilities and preferred_capabilities are rejected. destination_authorized is always
false (enforced by the ReferralResult model). No eligible candidate is a 200 result, not an error.
Real mode engine: api/v2/referral_engine.py.
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from api.v2.dependencies import get_referral_service
from api.v2.models import ReferralRequest, ReferralResult

router = APIRouter(tags=["referrals"])


@router.post(
    "/v2/referrals/evaluate",
    response_model=ReferralResult,
    operation_id="postReferralEvaluate",
    summary="Evaluate referral candidates",
    responses={
        409: {"description": "DATASET_VERSION_MISMATCH or RULES_VERSION_MISMATCH"},
        422: {"description": "INVALID_REQUEST"},
    },
)
async def post_referral_evaluate(
    body: ReferralRequest,
    service: Annotated[Any, Depends(get_referral_service)],
) -> dict:
    return await service.evaluate(body.model_dump(mode="json"))
