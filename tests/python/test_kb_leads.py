"""Tests for scripts/v2/normalise_kb_leads.py. Synthetic inputs only, except the optional real-output check.

Covers: an unmapped code is never written as a capability; an ambiguous identity is not mapped; an out-of-bbox
coordinate is flagged; every lead is unverified_lead without a quote; current_operational_status is never inferred.
"""

from __future__ import annotations

import csv
import importlib.util
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "v2" / "normalise_kb_leads.py"
STAGING = ROOT / "data" / "statewide" / "staging"

_spec = importlib.util.spec_from_file_location("normalise_kb_leads", SCRIPT)
kb = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(kb)

CODES = {"ct", "icu", "blood_bank", "orthopaedics"}
ALIASES = {"haemotology": "haematology", "pmr": "physical_medicine_rehabilitation"}
CODES_WITH_ALIAS_TARGETS = CODES | {"haematology", "physical_medicine_rehabilitation"}


def _evidence(**overrides) -> dict:
    row = {
        "evidence_id": "GH-E1",
        "hospital_id": "NK48-1",
        "source_id": "tnmsc22",
        "source_url": "https://example.org/report.pdf",
        "source_locator": "page 3",
        "capability_code": "ct",
        "claim": "Centre lists CT at Test Hospital.",
        "evidence_type": "historical_documented",
        "quantity": "",
        "unit": "",
        "limitations": "historical only",
        "identity_match_method": "reviewed_named_institution",
        "current_operational_status": "open",
        "source_pack": "final",
        "in_partial_pack": False,
    }
    row.update(overrides)
    return row


TRAUMA = {
    "NK48-1": {"hospital_id": "NK48-1", "hospital_name": "Test Hospital, Ariyalur TN.", "district": "Ariyalur",
               "identity_review_required": "false", "review_notes": ""},
}
RELEASE = {
    "cmchis-h_1": {"hospital_id": "cmchis-h_1", "name_en": "Test Hospital, Ariyalur TN.", "district": "Ariyalur",
                   "lat": 11.14, "lon": 79.07},
}
LINKS = {"NK48-1": "cmchis-h_1"}
DISTRICTS = {"ariyalur": "Ariyalur", "tiruchirappalli": "Tiruchirappalli"}


def _leads(evidence, trauma=TRAUMA, links=LINKS, release=RELEASE, codes=CODES_WITH_ALIAS_TARGETS):
    return kb.build_leads(evidence, trauma, links, release, {"tnmsc22": {"retrieval_status": "retrieved"}},
                          codes, ALIASES, DISTRICTS)[0]


# ---------------------------------------------------------------- codes


def test_unmapped_code_is_never_written_as_capability():
    leads = _leads([_evidence(capability_code="ct_scanner"), _evidence(evidence_id="GH-E2",
                                                                      capability_code="follow_up_procedure")])
    for lead in leads:
        assert lead["capability_code"] == "unmapped_code"
        assert lead["capability_code"] not in ("ct_scanner", "follow_up_procedure")
        assert lead["code_resolution"] == "unmapped"
    assert leads[0]["raw_capability_code"] == "ct_scanner"


def test_alias_resolves_only_to_a_catalogue_code():
    leads = _leads([_evidence(capability_code="haemotology")])
    assert leads[0]["capability_code"] == "haematology"
    assert leads[0]["code_resolution"] == "alias"
    # An alias whose target is not a known code must not resolve.
    assert kb.resolve_code("pmr", {"ct"}, {"pmr": "missing_code"}) == ("unmapped_code", "unmapped")


def test_every_written_code_is_in_catalogue_or_unmapped():
    leads = _leads([_evidence(evidence_id="A", capability_code="ct"),
                    _evidence(evidence_id="B", capability_code="blood_bank", claim="other"),
                    _evidence(evidence_id="C", capability_code="xyz_unknown", claim="third")])
    for lead in leads:
        assert lead["capability_code"] in CODES_WITH_ALIAS_TARGETS | {"unmapped_code"}


# ---------------------------------------------------------------- identity


def test_matched_identity_maps_only_with_name_and_district_agreement():
    lead = _leads([_evidence()])[0]
    assert lead["identity_status"] == "matched_high"
    assert lead["identity_basis"] == "name+district+nk48"
    assert lead["release_hospital_id"] == "cmchis-h_1"


def test_ambiguous_identity_flag_is_not_mapped():
    trauma = {"NK48-1": {**TRAUMA["NK48-1"], "identity_review_required": "true"}}
    lead = _leads([_evidence()], trauma=trauma)[0]
    assert lead["identity_status"] == "ambiguous"
    assert lead["release_hospital_id"] == ""


def test_name_disagreement_is_ambiguous_not_mapped():
    release = {"cmchis-h_1": {**RELEASE["cmchis-h_1"], "name_en": "Other Hospital"}}
    lead = _leads([_evidence()], release=release)[0]
    assert lead["identity_status"] == "ambiguous"
    assert lead["identity_basis"] == "name_disagrees_with_release"
    assert lead["release_hospital_id"] == ""


def test_district_disagreement_is_ambiguous_not_mapped():
    release = {"cmchis-h_1": {**RELEASE["cmchis-h_1"], "district": "Perambalur"}}
    lead = _leads([_evidence()], release=release)[0]
    assert lead["identity_status"] == "ambiguous"
    assert lead["release_hospital_id"] == ""


def test_release_id_shared_by_two_kb_ids_is_ambiguous():
    trauma = {**TRAUMA, "NK48-2": {**TRAUMA["NK48-1"], "hospital_id": "NK48-2"}}
    links = {"NK48-1": "cmchis-h_1", "NK48-2": "cmchis-h_1"}
    evidence = [_evidence(), _evidence(evidence_id="GH-E9", hospital_id="NK48-2", claim="other")]
    leads = _leads(evidence, trauma=trauma, links=links)
    assert {l["identity_status"] for l in leads} == {"ambiguous"}
    assert all(l["release_hospital_id"] == "" for l in leads)


def test_unlinked_taei_id_is_unmatched():
    trauma = {"TAEI-048": {**TRAUMA["NK48-1"], "hospital_id": "TAEI-048"}}
    lead = _leads([_evidence(hospital_id="TAEI-048")], trauma=trauma, links={})[0]
    assert lead["identity_status"] == "unmatched"
    assert lead["release_hospital_id"] == ""


# ---------------------------------------------------------------- coordinates


def test_out_of_bbox_coordinate_is_flagged():
    rows = [
        {"hospital_id": "NK48-194", "latitude": "11.5626043441759", "longitude": "76.1617027818016",
         "source_id": "nk48", "coordinate_status": "candidate_unverified", "duplicate_point_count": "1"},
        {"hospital_id": "NK48-1", "latitude": "11.14", "longitude": "79.07", "source_id": "nk48",
         "coordinate_status": "candidate_unverified", "duplicate_point_count": "1"},
    ]
    out, counts = kb.clean_coordinates(rows, RELEASE, LINKS)
    flagged = {r["kb_hospital_id"]: r["flags"] for r in out}
    assert "outside_tn_bbox" in flagged["NK48-194"]
    assert "outside_tn_bbox" not in flagged["NK48-1"]
    assert counts["outside_tn_bbox"] == 1


def test_shared_coordinate_pair_is_flagged_as_duplicate():
    rows = [
        {"hospital_id": "NK48-1", "latitude": "11.14", "longitude": "79.07", "source_id": "nk48",
         "coordinate_status": "", "duplicate_point_count": "2"},
        {"hospital_id": "NK48-2", "latitude": "11.14", "longitude": "79.07", "source_id": "nk48",
         "coordinate_status": "", "duplicate_point_count": "2"},
    ]
    out, _ = kb.clean_coordinates(rows, RELEASE, LINKS)
    assert all("duplicate_coordinate_pair" in r["flags"] for r in out)


# ---------------------------------------------------------------- verification and status


def test_every_lead_is_unverified_lead_without_a_quote():
    leads = _leads([_evidence(), _evidence(evidence_id="GH-E2", claim="second claim")])
    assert leads and all(l["verification_status"] == "unverified_lead" for l in leads)
    assert all(l["verbatim_quote"] == "" for l in leads)


def test_current_operational_status_is_never_inferred():
    # The source row says "open". The lead must still say unknown.
    leads = _leads([_evidence(current_operational_status="open")])
    assert leads[0]["current_operational_status"] == "unknown"


def test_exact_duplicate_claims_collapse_and_keep_all_evidence_ids():
    evidence = [_evidence(evidence_id="GH-E1"), _evidence(evidence_id="GH-E5"), _evidence(evidence_id="GH-E7",
                                                                                         claim="different")]
    leads = _leads(evidence)
    assert len(leads) == 2
    merged = next(l for l in leads if l["claim_text"].startswith("Centre lists"))
    assert merged["evidence_id_count"] == 2
    assert merged["evidence_ids"] == "GH-E1;GH-E5"


def test_limitation_rows_are_polarity_limitation():
    lead = _leads([_evidence(evidence_type="explicit_limitation")])[0]
    assert lead["claim_polarity"] == "limitation"


# ---------------------------------------------------------------- real output (optional)


@pytest.mark.skipif(not (STAGING / "kb_leads.csv").exists(), reason="local staging output not built")
def test_real_staging_output_keeps_invariants():
    with (STAGING / "kb_leads.csv").open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows
    catalogue_codes, _ = kb.load_code_catalogue(ROOT / "config" / "v2")
    for row in rows:
        assert row["verification_status"] == "unverified_lead"
        assert row["current_operational_status"] == "unknown"
        assert row["capability_code"] == "unmapped_code" or row["capability_code"] in catalogue_codes
        if row["identity_status"] != "matched_high":
            assert row["release_hospital_id"] == ""
    assert len({r["lead_id"] for r in rows}) == len(rows)
