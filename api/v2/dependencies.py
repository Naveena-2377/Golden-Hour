"""FastAPI dependencies for /v2 services. Owner: M2.

Services live on app.state.v2_services, built once per app by api.v2.build_services. Route handlers
depend on the get_* functions below, so a test or M2-02 can swap an implementation with
app.dependency_overrides[get_hospital_repository] = ... without touching routes.

Real mode wires only the SQLite hospital repository (DATABASE_URL). Routing, voice and the rules services are
not wired in real mode, so their getters raise a 503 with state not_configured.
In mock mode, a release folder at DATASET_DIR/<DATASET_VERSION> (default data/statewide/releases) replaces the
synthetic manifest with the release manifest, converted by api.v2.release_manifest.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import Request

from api.v2.config import V2Settings
from api.v2.errors import ServiceNotConfigured
from api.v2.navigation_real import RealNavigationService
from api.v2.release_manifest import (
    RELEASES_ROOT,
    REPO_ROOT,
    ManifestOverlayRepository,
    load_release_manifest,
)
from api.v2.enrichment import overlay_for_path
from api.v2.referral_engine import build_real_referral_service
from api.v2.repository import SqliteHospitalRepository
from api.v2.routing_osrm import OsrmRoutingClient
from core_v2.mocks import (
    MockAssessmentService,
    MockGuidanceService,
    MockHospitalRepository,
    MockNavigationService,
    MockReferralService,
    MockRoutingClient,
    MockVoiceService,
)


@dataclass
class V2Services:
    """Service instances for one app. None means not wired (real mode)."""

    hospital_repository: Any | None = None
    assessment: Any | None = None
    referral: Any | None = None
    navigation: Any | None = None
    # Road routing client (OSRM in real mode). Used by the incident navigation workflow (WS4).
    routing: Any | None = None
    guidance: Any | None = None
    voice: Any | None = None
    # Per-dependency state for /v2/health. Only mock or configured/not_configured, never ready.
    states: dict[str, str] = field(default_factory=dict)


def _sqlite_path(database_url: str) -> Path:
    prefix = "sqlite:///"
    return Path(database_url.removeprefix(prefix))


def _dataset_dir() -> Path:
    raw = (os.environ.get("DATASET_DIR") or "").strip()
    if not raw:
        return RELEASES_ROOT
    path = Path(raw)
    return path if path.is_absolute() else REPO_ROOT / path


def build_services(settings: V2Settings) -> V2Services:
    """Mock mode: core_v2 mocks, created once, with the release manifest when a release is present.
    Real mode: the SQLite hospital repository when DATABASE_URL is set. Other services stay not_configured."""
    if not settings.is_mock:
        repo = SqliteHospitalRepository(_sqlite_path(settings.database_url)) if settings.database_url else None
        routing = OsrmRoutingClient(settings.osrm_url) if settings.osrm_url else None
        navigation = (
            RealNavigationService(repo, routing, settings.dataset_version)
            if repo is not None and routing is not None
            else None
        )
        # Referral needs the release repository and road routing. It fails closed (not_configured) otherwise.
        referral = (
            build_real_referral_service(
                repo,
                routing,
                dataset_version=settings.dataset_version,
                clinical_rules_approved=settings.clinical_rules_approved,
                overlay=lambda: overlay_for_path(settings.hospital_overlay_path),
            )
            if repo is not None and routing is not None
            else None
        )
        return V2Services(
            hospital_repository=repo,
            navigation=navigation,
            referral=referral,
            routing=routing,
            states={
                "database": "configured" if repo is not None else "not_configured",
                "routing": "configured" if routing is not None else "not_configured",
                # Voice is configured only when ENABLE_REAL_VOICE is on. Its state is never "ready" here.
                "voice": "configured" if settings.enable_real_voice else "not_configured",
            },
        )

    repo = MockHospitalRepository()
    release = load_release_manifest(_dataset_dir(), settings.dataset_version)
    if release is not None:
        repo = ManifestOverlayRepository(repo, release)
    routing = MockRoutingClient()
    assessment = MockAssessmentService()
    return V2Services(
        hospital_repository=repo,
        assessment=assessment,
        referral=MockReferralService(repo, assessment, routing, dataset_version=settings.dataset_version),
        navigation=MockNavigationService(repo, routing, dataset_version=settings.dataset_version),
        routing=routing,
        guidance=MockGuidanceService(demo=settings.demo_mode),
        voice=MockVoiceService(max_frame_bytes=32_000),
        states={"database": "mock", "routing": "mock", "voice": "mock"},
    )


def get_services(request: Request) -> V2Services:
    services = getattr(request.app.state, "v2_services", None)
    if services is None:
        raise ServiceNotConfigured("v2 services are not installed on this app")
    return services


def _require(services: V2Services, attr: str, label: str) -> Any:
    service = getattr(services, attr)
    if service is None:
        raise ServiceNotConfigured(
            f"{label} is not_configured in this build. The real implementation is not wired yet.",
            details={"dependency": label},
        )
    return service


def get_hospital_repository(request: Request) -> Any:
    return _require(get_services(request), "hospital_repository", "hospital repository")


def get_assessment_service(request: Request) -> Any:
    return _require(get_services(request), "assessment", "assessment service")


def get_referral_service(request: Request) -> Any:
    return _require(get_services(request), "referral", "referral service")


def get_navigation_service(request: Request) -> Any:
    return _require(get_services(request), "navigation", "navigation service")


def get_guidance_service(request: Request) -> Any:
    return _require(get_services(request), "guidance", "guidance service")


def get_voice_service(request: Request) -> Any:
    return _require(get_services(request), "voice", "voice service")
