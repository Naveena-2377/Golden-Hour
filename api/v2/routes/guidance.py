"""POST /v2/guidance. Owner: M2.

Two request shapes share this path:
- Reviewed guidance (guidance_ids, language, rules_version): unchanged. Approved content only when DEMO_MODE is
  off. In demo mode, draft items are returned with review_status draft and a warning. The route re-checks the
  content policy so a service cannot leak drafts outside demo.
- Bystander first aid (report, language): the model selects one sourced card from config/v2/first_aid_cards.yaml.
  It never writes instruction text. See api/v2/first_aid.py. This shape does not need the guidance service.
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError

from api.v2.dependencies import get_guidance_service
from api.v2.first_aid import FirstAidRequest, select_first_aid
from api.v2.models import GuidanceRequest, GuidanceResponse
from core_v2.providers.llm import AnthropicLLMExtractor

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


def get_first_aid_selector() -> AnthropicLLMExtractor:
    """The model adapter. Tests override this dependency with a fake. The adapter refuses to run unless
    ENABLE_REAL_LLM is true."""
    return AnthropicLLMExtractor()


@router.post(
    "/v2/guidance",
    operation_id="postGuidance",
    summary="Reviewed guidance content, or a sourced bystander first-aid card selection",
    responses={409: {"description": "RULES_VERSION_MISMATCH"}, 422: {"description": "INVALID_REQUEST"}},
)
async def post_guidance(
    request: Request,
    body: Annotated[dict[str, Any], Body(...)],
    selector: Annotated[Any, Depends(get_first_aid_selector)],
) -> dict:
    # Dispatch on shape. The body is checked by hand so the reviewed-guidance path keeps its original order:
    # the guidance service is resolved (503 when not wired) before the reviewed-guidance body is validated.
    if "report" in body:
        try:
            first_aid = FirstAidRequest.model_validate(body)
        except ValidationError as exc:
            raise RequestValidationError(exc.errors()) from exc
        return await select_first_aid(first_aid, selector=selector)
    service = get_guidance_service(request)
    try:
        guidance = GuidanceRequest.model_validate(body)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc
    result = service.retrieve(guidance.model_dump(mode="json"))
    return GuidanceResponse.model_validate(
        _apply_content_policy(result, demo=request.app.state.v2_settings.demo_mode)
    ).model_dump(mode="json")
