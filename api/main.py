"""OWNER: M3. FastAPI app. Contract: docs/05_API_CONTRACT.md. Add routers from api/routes/ here.

/v2 (Golden Hour 2.0, owner M2) is installed by api.v2.install. Its CORS policy applies to /v2 only;
the v1 CORS policy below applies to every path except /v2 and is otherwise unchanged.
"""
from datetime import UTC, datetime

from fastapi import FastAPI

from . import settings
from .v2 import PathScopedCORS
from .v2 import install as install_v2

app = FastAPI(title="Golden Hour API", version="1.1")
app.add_middleware(PathScopedCORS, origins=settings.CORS_ORIGINS, methods=["*"], headers=["*"], exclude_prefix="/v2")
install_v2(app)


@app.get("/v1/health")
def health():
    return {"status": "ok", "time": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}

# TODO(M3-03..M3-06): include routers: packs, nearby, events, alerts, gaps, cards, admin, auth.
# TODO(M3): error handler returning {"error": {"code", "message", "details"}} per contract.
