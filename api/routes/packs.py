"""GET /v1/packs/{corridor}/manifest and /v1/packs/{corridor}/{version}. Public. Contract: docs/05_API_CONTRACT.md section 3."""
import json

from fastapi import APIRouter
from fastapi.responses import Response

from api.services import real_data

router = APIRouter(prefix="/v1", tags=["packs"])


@router.get("/packs/{corridor}/manifest")
def get_manifest(corridor: str) -> Response:
    manifest = real_data.load_manifest(corridor)
    return Response(
        content=json.dumps(manifest).encode("utf-8"),
        media_type="application/json",
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/packs/{corridor}/{version}")
def get_pack(corridor: str, version: str) -> Response:
    data = real_data.pack_bytes(corridor, version)
    return Response(
        content=data,
        media_type="application/json",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )
