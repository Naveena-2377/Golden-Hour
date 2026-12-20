"""Identity-matching rules for the hospital enrichment script.

Synthetic fixtures only. No real hospital rows, phone numbers or patient data.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def eh():
    spec = importlib.util.spec_from_file_location(
        "enrich_hospitals", ROOT / "scripts" / "v2" / "enrich_hospitals.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def hospital(hid: str, name: str, district: str) -> dict:
    return {"hospital_id": hid, "hospital_name": name, "district": district}


FIXTURE = [
    hospital("T-001", "Govt. Medical College Hospital, Alphatown", "Alpha"),
    hospital("T-002", "Govt. Hospital, Alphatown", "Alpha"),
    hospital("T-003", "PSV Hospital, Betaville", "Beta"),
    hospital("T-004", "Govt. Head Quarters Hospital, Betaville", "Beta"),
    hospital("T-005", "Govt. Head Quarters Hospital, Gamma Nagar", "Gamma"),
    hospital("T-006", "Government Medical College, Deltapur", "Delta"),
]


def test_exact_name_in_same_district_matches_unambiguously(eh):
    decision, _ = eh.match_candidates("Govt. Head Quarters Hospital, Gamma Nagar", "Gamma", FIXTURE)
    assert decision == "matched_unambiguous"


def test_bare_place_name_never_matches_a_named_hospital(eh):
    # Source is only a place name; the only candidate is PSV Hospital, Betaville.
    # Its name-specific word (PSV) is not in the source, so it must not be auto-matched.
    decision, _ = eh.match_candidates("Betaville", "Beta", [FIXTURE[2]])
    assert decision == "ambiguous_review"


def test_medical_college_is_not_merged_with_head_quarters_hospital(eh):
    # Same town, different facility class: must go to review, never auto-merge.
    decision, _ = eh.match_candidates("Govt. Medical College Hospital, Deltapur", "Delta", FIXTURE)
    assert decision == "matched_unambiguous"  # exact class and name match on T-006
    decision_hq, _ = eh.match_candidates("Govt. Head Quarters Hospital, Deltapur", "Delta", FIXTURE)
    assert decision_hq != "matched_unambiguous"


def test_unknown_name_is_unmatched(eh):
    decision, _ = eh.match_candidates("Completely Different Facility", "Epsilon", FIXTURE)
    assert decision == "unmatched"


def test_district_alias_resolves_known_variant(eh):
    assert eh.canonical_district("Thiruvallur") == "Tiruvallur"
    assert eh.canonical_district("Maiyiladuthurai") == "Mayiladuthurai"


def test_blank_district_never_equals_another_blank(eh):
    assert eh.canonical_district("") is None
    assert eh.canonical_district(None) is None
