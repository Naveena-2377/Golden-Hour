"""Deterministic mocks for M2 integration. Every output is labelled MOCK and built from synthetic fixtures.

Mock outputs are not clinical guidance and not routing results. They exist so M2 and the frontend can
integrate before the real core is ready. Swap them through dependency injection only.
"""
from core_v2.mocks.services import (
    MockAssessmentService,
    MockGuidanceService,
    MockHospitalRepository,
    MockNavigationService,
    MockReferralService,
    MockRoutingClient,
    default_fixtures_dir,
)
from core_v2.mocks.voice import MockVoiceService

__all__ = [
    "MockAssessmentService", "MockGuidanceService", "MockHospitalRepository", "MockNavigationService",
    "MockReferralService", "MockRoutingClient", "MockVoiceService", "default_fixtures_dir",
]
