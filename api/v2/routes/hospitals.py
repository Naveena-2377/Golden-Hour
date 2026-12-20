"""POST /v2/hospitals/nearby and GET /v2/hospitals/{hospital_id}. Owner: M2.

Nearby search is informational. It is not a referral, and its limit does not constrain referral search.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query, Request

from api.v2.enrichment import overlay_for_path
from api.v2.models import (
    STABLE_ID_PATTERN,
    VERSION_PATTERN,
    HospitalDetailsResponseWithOverlay,
    NearbyRequest,
    NearbyResponseWithOverlay,
)
from api.v2.routes import RepositoryDep, require_dataset_version

router = APIRouter(tags=["hospitals"])


def _overlay_block(request: Request, hospital_ids: list[str], active_version: str) -> dict | None:
    """Overlay view for the given hospitals. None when the overlay is not configured (release-only data).

    An overlay linked to a different release, or one that cannot be read, reports unavailable with no facts.
    """
    settings = getattr(request.app.state, "v2_settings", None)
    index = overlay_for_path(getattr(settings, "hospital_overlay_path", None))
    if index.state == "not_configured":
        return None
    if not index.usable_for(active_version):
        return {"state": "unavailable", "hospitals": []}
    return {
        "state": "configured",
        "hospitals": [
            {
                "hospital_id": hospital_id,
                "attached": index.is_attached(hospital_id),
                "fields": [f.as_dict() for f in index.fields_for(hospital_id)],
            }
            for hospital_id in hospital_ids
        ],
    }


@router.post(
    "/v2/hospitals/nearby",
    response_model=NearbyResponseWithOverlay,
    operation_id="postNearbyHospitals",
    summary="Informational nearby search",
    responses={409: {"description": "DATASET_VERSION_MISMATCH"}, 422: {"description": "INVALID_REQUEST"}},
)
def post_nearby_hospitals(body: NearbyRequest, request: Request, repo: RepositoryDep) -> dict:
    active = require_dataset_version(repo, body.dataset_version)
    found = repo.search({"lat": body.origin.lat, "lon": body.origin.lon}, {})
    hospitals = found[: body.limit]
    complete = len(found) <= body.limit
    warnings = [] if complete else [
        f"Showing {len(hospitals)} of {len(found)} directory records. Informational only, not a referral."
    ]
    return {
        "hospitals": hospitals,
        "search_complete": complete,
        "dataset_version": active,
        "warnings": warnings,
        "overlay": _overlay_block(request, [h["hospital_id"] for h in hospitals], active),
    }


@router.get(
    "/v2/hospitals/{hospital_id}",
    response_model=HospitalDetailsResponseWithOverlay,
    operation_id="getHospital",
    summary="Evidence-backed hospital detail",
    responses={404: {"description": "HOSPITAL_NOT_FOUND"}, 409: {"description": "DATASET_VERSION_MISMATCH"}},
)
def get_hospital(
    hospital_id: Annotated[str, Path(pattern=STABLE_ID_PATTERN)],
    request: Request,
    repo: RepositoryDep,
    dataset_version: Annotated[str | None, Query(pattern=VERSION_PATTERN)] = None,
) -> dict:
    active = require_dataset_version(repo, dataset_version)
    hospital = repo.get(hospital_id, dataset_version)  # raises HOSPITAL_NOT_FOUND
    evidence = repo.get_evidence(hospital.get("evidence_ids", []))
    return {
        "hospital": hospital,
        "evidence": evidence,
        "dataset_version": active,
        "overlay": _overlay_block(request, [hospital_id], active),
    }
