"""POST /v2/guidance. Owner: M2.

Approved content only when DEMO_MODE is off. In demo mode, draft items are returned with review_status
draft and a warning. The route re-checks the content policy so a service cannot leak drafts outside demo.
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request

from api.v2.dependencies import get_guidance_service
from api.v2.models import GuidanceRequest, GuidanceResponse

router = APIRouter(tags=["guidance"])

DRAFT_WARNING = "DRAFT content shown in demo mode. Not approved."
NO_APPROVED_WARNING = "No approved guidance content is available in this build"


def _apply_content_policy(result: dict, demo: bool) -> dict:
    items = list(result.get("items") or [])
    warnings = list(result.get("warnings") or [])
    if not demo:
        approved = [item for item in items if item.get("review_status") == "approved"]
        if len(approved) != len(items):
            warnings.append("Draft guidance withheld: DEMO_MODE is off.")
        items = approved
        if not items and NO_APPROVED_WARNING not in warnings:
            warnings.append(NO_APPROVED_WARNING)
    elif any(item.get("review_status") == "draft" for item in items) and not any("DRAFT" in w for w in warnings):
        warnings.append(DRAFT_WARNING)
    return {"items": items, "warnings": warnings}


@router.post(
    "/v2/guidance",
    response_model=GuidanceResponse,
    operation_id="postGuidance",
    summary="Reviewed guidance content",
    responses={409: {"description": "RULES_VERSION_MISMATCH"}, 422: {"description": "INVALID_REQUEST"}},
)
def post_guidance(
    body: GuidanceRequest,
    request: Request,
    service: Annotated[Any, Depends(get_guidance_service)],
) -> dict:
    result = service.retrieve(body.model_dump(mode="json"))
    return _apply_content_policy(result, demo=request.app.state.v2_settings.demo_mode)
