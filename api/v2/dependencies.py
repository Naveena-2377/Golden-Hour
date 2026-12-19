"""FastAPI dependencies for /v2 services. Owner: M2.

Services live on app.state.v2_services, built once per app by api.v2.build_services. Route handlers
depend on the get_* functions below, so a test or M2-02 can swap an implementation with
app.dependency_overrides[get_hospital_repository] = ... without touching routes.

In real mode nothing is wired yet (M2-02 adds the SQLite repository), so each getter raises a 503
with state not_configured.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from fastapi import Request

from api.v2.config import V2Settings
from api.v2.errors import ServiceNotConfigured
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
    guidance: Any | None = None
    voice: Any | None = None
    # Per-dependency state for /v2/health. Only mock or configured/not_configured, never ready.
    states: dict[str, str] = field(default_factory=dict)


def build_services(settings: V2Settings) -> V2Services:
    """Mock mode: one set of core_v2 mocks, created once. Real mode: nothing wired yet."""
    if not settings.is_mock:
        return V2Services(states={"database": "not_configured", "routing": "not_configured", "voice": "not_configured"})

    repo = MockHospitalRepository()
    routing = MockRoutingClient()
    assessment = MockAssessmentService()
    return V2Services(
        hospital_repository=repo,
        assessment=assessment,
        referral=MockReferralService(repo, assessment, routing, dataset_version=settings.dataset_version),
        navigation=MockNavigationService(repo, routing, dataset_version=settings.dataset_version),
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
