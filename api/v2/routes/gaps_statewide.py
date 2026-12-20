"""GET /v2/gaps/statewide. Owner: WS6.

Serves the locally built statewide road-time grid (MOCK RULE, NOT CLINICAL). The file lives in
data/out/gaps/statewide/ (git-ignored) and is produced by scripts/v2/build_statewide_gap.py from
OSRM road times. Nothing is computed or simulated here. If the file is absent or not labelled as
the mock rule, the endpoint returns the standard 503 envelope (ServiceNotConfigured) instead.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from api.v2.errors import ServiceNotConfigured

router = APIRouter(tags=["gaps"])

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_STATEWIDE_GAP = REPO_ROOT / "data" / "out" / "gaps" / "statewide" / "statewide_gaps.geojson"
EXPECTED_LABEL = "MOCK RULE, NOT CLINICAL"


def statewide_gap_path() -> Path:
    override = os.environ.get("STATEWIDE_GAP_PATH", "").strip()
    return Path(override) if override else DEFAULT_STATEWIDE_GAP


def load_statewide_gap(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ServiceNotConfigured(
            "statewide gap output is not built; run scripts/v2/build_statewide_gap.py"
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ServiceNotConfigured("statewide gap output is unreadable") from exc
    if not isinstance(data, dict) or data.get("label") != EXPECTED_LABEL:
        raise ServiceNotConfigured("statewide gap output is not labelled as the mock rule")
    return data


@router.get(
    "/v2/gaps/statewide",
    operation_id="getStatewideGapMap",
    summary="Statewide road-time grid (MOCK RULE, NOT CLINICAL)",
    responses={503: {"description": "output not built or not labelled"}},
    include_in_schema=False,  # not in contracts/v2/openapi.yaml; a contract change needs team sign-off
)
def get_statewide_gap() -> JSONResponse:
    data = load_statewide_gap(statewide_gap_path())
    return JSONResponse(content=data, headers={"Cache-Control": "no-store"})
