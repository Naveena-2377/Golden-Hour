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
from api.v2.models import GuidanceRequest, GuidanceResponse, GuidanceRouteRequest
from core_v2.providers.llm import AnthropicLLMExtractor

router = APIRouter(tags=["guidance"])

# The OpenAPI requestBody is the typed model's schema. The handler keeps a dict parameter only so the
# reviewed-guidance path still resolves the guidance service (503 when not wired) before body validation.
GUIDANCE_REQUEST_BODY = {
    "required": True,
    "content": {"application/json": {"schema": GuidanceRouteRequest.model_json_schema()}},
}


def _validate_body(body: dict[str, Any]) -> GuidanceRouteRequest:
    try:
        return GuidanceRouteRequest.model_validate(body)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc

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
    openapi_extra={"requestBody": GUIDANCE_REQUEST_BODY},
)
async def post_guidance(
    request: Request,
    body: Annotated[dict[str, Any], Body(...)],
    selector: Annotated[Any, Depends(get_first_aid_selector)],
) -> dict:
    # Dispatch on shape: a non-null report is the first-aid form.
    if body.get("report") is not None:
        typed = _validate_body(body)
        first_aid = FirstAidRequest(report=typed.report, language=typed.language)
        return await select_first_aid(first_aid, selector=selector)
    service = get_guidance_service(request)
    typed = _validate_body(body)
    guidance = GuidanceRequest(guidance_ids=typed.guidance_ids, language=typed.language,
                               rules_version=typed.rules_version)
    result = service.retrieve(guidance.model_dump(mode="json"))
    return GuidanceResponse.model_validate(
        _apply_content_policy(result, demo=request.app.state.v2_settings.demo_mode)
    ).model_dump(mode="json")
