"""POST /v1/events: anonymous case log batches (docs/05_API_CONTRACT.md, FR-25). Owner: M3.

Returns 202 {accepted, duplicates} on success. Malformed batches return 400 so the helper drops them instead of
retrying forever. A payload with a personal or location key returns 400 PRIVACY_REJECTED and nothing is stored.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from api.errors_v1 import envelope
from api.services import case_log

router = APIRouter(prefix="/v1", tags=["events"])


class CaseEventIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    seq: int = Field(ge=1, le=2_147_483_647)
    ts: str = Field(min_length=1, max_length=40)
    type: str = Field(min_length=1, max_length=40)
    payload: dict[str, Any] = Field(default_factory=dict)


class EventsIn(BaseModel):
    model_config = ConfigDict(extra="ignore")
    case_id: str = Field(pattern=case_log.CASE_ID_RE.pattern)
    pack_version: str = Field(pattern=case_log.VERSION_RE.pattern)
    rules_version: str = Field(pattern=case_log.VERSION_RE.pattern)
    events: list[CaseEventIn] = Field(min_length=1, max_length=case_log.MAX_BATCH)


@router.post("/events", status_code=202, summary="Append anonymous case events (idempotent on case_id and seq)")
async def post_events(request: Request) -> JSONResponse:
    try:
        raw = await request.json()
    except ValueError:
        return envelope(400, "VALIDATION_ERROR", "Body must be JSON.")
    try:
        body = EventsIn.model_validate(raw)
    except ValidationError as exc:
        fields = sorted({".".join(str(p) for p in err["loc"]) or "body" for err in exc.errors()})
        return envelope(400, "VALIDATION_ERROR", "Invalid event batch.", {"fields": fields})
    try:
        result = case_log.store_events(body.model_dump())
    except case_log.PrivacyRejected:
        return envelope(400, "PRIVACY_REJECTED", "Payload contains a forbidden personal or location key.")
    except ValueError as exc:
        return envelope(400, "VALIDATION_ERROR", str(exc))
    return JSONResponse(status_code=202, content=result)
