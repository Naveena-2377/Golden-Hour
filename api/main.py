"""OWNER: M3. FastAPI app. Contract: docs/05_API_CONTRACT.md. Add routers from api/routes/ here."""
from datetime import datetime, timezone
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from . import settings

app = FastAPI(title="Golden Hour API", version="1.1")
app.add_middleware(CORSMiddleware, allow_origins=settings.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])


@app.get("/v1/health")
def health():
    return {"status": "ok", "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}

# TODO(M3-03..M3-06): include routers: packs, nearby, events, alerts, gaps, cards, admin, auth.
# TODO(M3): error handler returning {"error": {"code", "message", "details"}} per contract.
