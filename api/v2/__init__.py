"""Golden Hour 2.0 backend (/v2). Owner: M2.

install(app) wires the v2 settings, services, router, exception handlers and the /v2-only CORS policy.
api/main.py calls it once. Tests can call it on a fresh FastAPI() with a custom V2Settings.
"""
from __future__ import annotations

from collections.abc import Iterable

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from api.v2.config import V2Settings, load_settings
from api.v2.dependencies import build_services
from api.v2.errors import register_exception_handlers
from api.v2.router import router
from api.v2.security import install_security
from api.v2.voice_gateway import voice_router

V2_PREFIX = "/v2"


class PathScopedCORS:
    """CORSMiddleware that applies only to paths under one prefix (include) or outside it (exclude).

    Used so the v2 origin list does not change v1 CORS behaviour, and the v1 list does not widen v2.
    """

    def __init__(self, app: ASGIApp, *, origins: Iterable[str], methods: list[str], headers: list[str],
                 include_prefix: str | None = None, exclude_prefix: str | None = None) -> None:
        self.app = app
        self.include_prefix = include_prefix
        self.exclude_prefix = exclude_prefix
        self.cors = CORSMiddleware(app, allow_origins=list(origins), allow_methods=methods, allow_headers=headers)

    @staticmethod
    def _under(path: str, prefix: str) -> bool:
        return path == prefix or path.startswith(prefix + "/")

    def _applies(self, path: str) -> bool:
        if self.include_prefix is not None:
            return self._under(path, self.include_prefix)
        if self.exclude_prefix is not None:
            return not self._under(path, self.exclude_prefix)
        return True

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] in ("http", "websocket") and self._applies(scope["path"]):
            await self.cors(scope, receive, send)
        else:
            await self.app(scope, receive, send)


def install(app: FastAPI, settings: V2Settings | None = None) -> V2Settings:
    cfg = settings if settings is not None else load_settings()
    # Startup validation first: an unsafe real-mode config stops here, before anything is wired.
    install_security(app, cfg)
    app.state.v2_settings = cfg
    app.state.v2_services = build_services(cfg)
    app.include_router(router)
    app.include_router(voice_router)  # /v2/ws/voice
    app.add_middleware(
        PathScopedCORS,
        origins=cfg.cors_origins,
        methods=["GET", "POST", "OPTIONS"],
        headers=["Content-Type", "X-Request-ID"],
        include_prefix=V2_PREFIX,
    )
    register_exception_handlers(app)
    return cfg


__all__ = ["PathScopedCORS", "V2Settings", "install", "load_settings"]
