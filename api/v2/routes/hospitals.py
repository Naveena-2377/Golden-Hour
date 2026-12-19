"""POST /v2/hospitals/nearby and GET /v2/hospitals/{hospital_id}. Owner: M2.

Nearby search is informational. It is not a referral, and its limit does not constrain referral search.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Query

from api.v2.models import (
    STABLE_ID_PATTERN,
    VERSION_PATTERN,
    HospitalDetailsResponse,
    NearbyRequest,
    NearbyResponse,
)
from api.v2.routes import RepositoryDep, require_dataset_version

router = APIRouter(tags=["hospitals"])


@router.post(
    "/v2/hospitals/nearby",
    response_model=NearbyResponse,
    operation_id="postNearbyHospitals",
    summary="Informational nearby search",
    responses={409: {"description": "DATASET_VERSION_MISMATCH"}, 422: {"description": "INVALID_REQUEST"}},
)
def post_nearby_hospitals(body: NearbyRequest, repo: RepositoryDep) -> dict:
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
    }


@router.get(
    "/v2/hospitals/{hospital_id}",
    response_model=HospitalDetailsResponse,
    operation_id="getHospital",
    summary="Evidence-backed hospital detail",
    responses={404: {"description": "HOSPITAL_NOT_FOUND"}, 409: {"description": "DATASET_VERSION_MISMATCH"}},
)
def get_hospital(
    hospital_id: Annotated[str, Path(pattern=STABLE_ID_PATTERN)],
    repo: RepositoryDep,
    dataset_version: Annotated[str | None, Query(pattern=VERSION_PATTERN)] = None,
) -> dict:
    active = require_dataset_version(repo, dataset_version)
    hospital = repo.get(hospital_id, dataset_version)  # raises HOSPITAL_NOT_FOUND
    evidence = repo.get_evidence(hospital.get("evidence_ids", []))
    return {"hospital": hospital, "evidence": evidence, "dataset_version": active}
