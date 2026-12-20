"""core_v2 ReferralService protocol conformance for the real referral engine. Owner: M2 (WS2).

Checks only the boundary: the real engine satisfies the protocol and its public constants keep the rules that
the protocol docstring promises (no destination authorisation, no inference from observations, a closed
vocabulary). Behaviour is tested in tests/api_v2/test_referrals_engine.py.
"""
from __future__ import annotations

import inspect

from api.v2.referral_engine import RealReferralService, load_capability_codes
from core_v2.interfaces import ReferralService


def test_real_referral_engine_satisfies_the_core_protocol():
    from api.v2.referral_engine import ClinicalGate, ReferralConfig

    service = RealReferralService(
        None, None, dataset_version="statewide-001", rules_version="2.0-draft-001",
        gate=ClinicalGate(approval_requested=False, rules_version="2.0-draft-001"),
        config=ReferralConfig(radii_m=(10_000.0,), max_route_checks=1, max_ranked_candidates=1, max_exclusions_listed=1),
        capability_codes=load_capability_codes(),
    )
    assert isinstance(service, ReferralService)
    assert inspect.iscoroutinefunction(RealReferralService.evaluate)


def test_vocabulary_is_the_closed_config_list():
    codes = load_capability_codes()
    assert {"ct", "mri", "emergency_department"} <= codes
    assert "breathing_difficulty" not in codes  # observations are not care requirements


def test_engine_source_never_sets_destination_authorized_true():
    import api.v2.referral_engine as engine

    source = inspect.getsource(engine)
    assert '"destination_authorized": False' in source
    assert '"destination_authorized": True' not in source
