"""/v2 router. Owner: M2.

Includes one router per area from api/v2/routes. Each route module declares full /v2 paths with the
operationIds from contracts/v2/openapi.yaml. The voice WebSocket (/v2/ws/voice) is not here; it lives in
api/v2/voice_gateway.py.
"""
from __future__ import annotations

from fastapi import APIRouter

from api.v2.routes import (
    assessment,
    assets,
    directory,
    gaps_statewide,
    guidance,
    health,
    hospitals,
    incidents,
    intake,
    navigation,
    referrals,
)

router = APIRouter()
for _module in (health, assets, hospitals, directory, assessment, referrals, navigation, guidance, incidents, gaps_statewide, intake):
    router.include_router(_module.router)
