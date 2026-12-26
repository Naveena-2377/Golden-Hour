"""OWNER: M3. FastAPI app. Contract: docs/05_API_CONTRACT.md. Add routers from api/routes/ here.

/v2 (Golden Hour 2.0, owner M2) is installed by api.v2.install. Its CORS policy applies to /v2 only;
the v1 CORS policy below applies to every path except /v2 and is otherwise unchanged.
"""
from datetime import UTC, datetime

from fastapi import FastAPI

from . import settings
from .errors_v1 import install_v1_errors
from .routes import events as events_routes
from .routes import exceptions as exceptions_routes
from .routes import gaps as gaps_routes
from .routes import packs as packs_routes
from .v2 import PathScopedCORS
from .v2 import install as install_v2

app = FastAPI(title="Golden Hour API", version="1.1")
app.add_middleware(PathScopedCORS, origins=settings.CORS_ORIGINS, methods=["*"], headers=["*"], exclude_prefix="/v2")
install_v2(app)
install_v1_errors(app)
app.include_router(packs_routes.router)
app.include_router(gaps_routes.router)
app.include_router(exceptions_routes.router)
app.include_router(events_routes.router)


@app.get("/v1/health")
def health():
    return {"status": "ok", "time": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")}

# Single-origin website (local only). Off unless GOLDEN_HOUR_SERVE_WEB=1 (set by scripts/start-local.ps1), so API
# tests are unaffected. Built with VITE_API_BASE empty, the helper and dashboard call this same origin.
# Mounted after the API routers, so /v1 and /v2 routes always win. The dashboard is served at /gaps/.
if __import__("os").environ.get("GOLDEN_HOUR_SERVE_WEB") == "1":
    from pathlib import Path as _Path

    from fastapi.staticfiles import StaticFiles as _StaticFiles

    _WEB = _Path(__file__).resolve().parents[1] / "web"
    _helper_dist = _WEB / "helper" / "dist-live"
    _dashboard_dist = _WEB / "dashboard" / "dist-live"
    if _dashboard_dist.is_dir():
        app.mount("/gaps", _StaticFiles(directory=_dashboard_dist, html=True), name="gaps-dashboard")
    if _helper_dist.is_dir():
        app.mount("/", _StaticFiles(directory=_helper_dist, html=True), name="helper-pwa")

# TODO(M3-03..M3-06): include routers: packs, nearby, events, alerts, gaps, cards, admin, auth.
# TODO(M3): error handler returning {"error": {"code", "message", "details"}} per contract.
