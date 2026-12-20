"""POST /v2/directory/nearby. Owner: M2.

General hospital directory. Not a referral and not a clinical candidate list. See api/v2/directory.py.
Needs the release database (real mode). In a build without it the route returns 503 PROVIDER_UNAVAILABLE.
"""
from __future__ import annotations

from fastapi import APIRouter, Request

from api.v2.dependencies import get_services
from api.v2.directory import DirectoryNearbyRequest, nearby_directory
from api.v2.errors import ServiceNotConfigured
from api.v2.repository import SqliteHospitalRepository

router = APIRouter(tags=["directory"])


@router.post(
    "/v2/directory/nearby",
    operation_id="postDirectoryNearby",
    summary="General hospital directory near a location (independent of clinical eligibility)",
    responses={
        409: {"description": "DATASET_VERSION_MISMATCH"},
        422: {"description": "INVALID_REQUEST"},
        503: {"description": "PROVIDER_UNAVAILABLE: release database not wired"},
    },
)
def post_directory_nearby(body: DirectoryNearbyRequest, request: Request) -> dict:
    services = get_services(request)
    repo = services.hospital_repository
    if not isinstance(repo, SqliteHospitalRepository):
        raise ServiceNotConfigured(
            "the directory needs the release database, which is not wired in this build",
            details={"dependency": "release database"},
        )
    return nearby_directory(
        repo.db_path,
        {"lat": body.origin.lat, "lon": body.origin.lon},
        routing=services.routing,
        radius_m=body.radius_m,
        limit=body.limit,
        dataset_version=body.dataset_version,
    )
