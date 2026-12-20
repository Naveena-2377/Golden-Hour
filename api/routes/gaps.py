"""GET /v1/gaps and GET /v1/gaps/stretches. Dashboard reads; public when GAPS_PUBLIC=true (default).

Contract: docs/05_API_CONTRACT.md section 4. Data comes from the real gap outputs in settings.GAPS_DIR.
"""
from typing import Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse

from api import settings
from api.services import real_data

router = APIRouter(prefix="/v1", tags=["gaps"])

Category = Literal["red", "yellow", "green"]
Period = Literal["day", "night"]
Dir = Literal["F", "R"]


def _require_access() -> None:
    # GAPS_PUBLIC=false means admin-only. api/ has no token verifier yet, so any bearer token is rejected.
    if not settings.GAPS_PUBLIC:
        raise HTTPException(401, "Sign in is required to read gap data.")


@router.get("/gaps")
def get_gaps(
    corridor: str = Query(...),
    category: Category = Query(...),
    period: Period = Query(...),
    dir: Dir | None = Query(None),
) -> JSONResponse:
    _require_access()
    data = real_data.load_gap_collection(corridor, category, period)
    if dir is None:
        body = data
    else:
        features = real_data.filter_features(data["features"], dir)
        body = {
            "type": "FeatureCollection",
            "summary": real_data.summarise(features, {"corridor": corridor, "category": category, "period": period}),
            "meta": data.get("meta", {}),
            "features": features,
        }
    return JSONResponse(content=body, headers={"Cache-Control": "no-cache"})


@router.get("/gaps/stretches")
def get_stretches(
    corridor: str = Query(...),
    category: Category = Query(...),
    period: Period = Query(...),
    min_gap: float = Query(10, ge=0, le=1000),
    dir: Dir | None = Query(None),
) -> JSONResponse:
    _require_access()
    data = real_data.load_gap_collection(corridor, category, period)
    features = real_data.filter_features(data["features"], dir)
    return JSONResponse(
        content={"min_gap": min_gap, "stretches": real_data.stretches_from(features, min_gap)},
        headers={"Cache-Control": "no-cache"},
    )
