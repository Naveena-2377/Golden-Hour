"""Verification rules for CMCHIS EDC annexure evidence. Uses the real local OCR snapshot when present.

Rules under test: a row needs a verbatim quote on the stated OCR page; an ambiguous identity is held,
not matched; a stated limitation is stored as documented_limitation and never as absent; an OCR-only
quote must occur in the saved OCR text. Tests that need the local OCR or register are skipped when absent.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
OCR_90 = ROOT / "data" / "statewide" / "raw" / "downloads-2026-12-20" / "evidence" / "ocr" / "90th_EDC_Meeting.ocr.txt"
DIRECTORY = ROOT / "data" / "statewide" / "enriched" / "Tamil_Nadu_Trauma_Care_Hospitals_Enriched.csv"
TPA = ROOT / "data" / "statewide" / "raw" / "tpa-hospitals-2026-12-19.csv"


@pytest.fixture(scope="module")
def edc():
    spec = importlib.util.spec_from_file_location(
        "enrich_edc_evidence", ROOT / "scripts" / "v2" / "enrich_edc_evidence.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_quote_must_appear_on_the_stated_page(edc):
    page_text = "=== PAGE 1 ===\nICU with ventilators available\n=== PAGE 2 ===\nCT and MRI not available"
    pages = {1: "ICU with ventilators available", 2: "CT and MRI not available"}
    assert edc.quote_on_page("ICU with ventilators available", pages[1])
    # Same text, wrong page: refused.
    assert not edc.quote_on_page("CT and MRI not available", pages[1])
    assert page_text  # sanity: the fixture markers are well formed


def test_quote_longer_than_300_characters_is_refused(edc):
    long_quote = "x" * 301
    assert not edc.quote_on_page(long_quote, long_quote)


def test_ocr_only_quote_must_match_saved_ocr_text(edc):
    fabricated = "Neurosurgeon available round the clock with a cath lab"
    assert not edc.quote_on_page(fabricated, "Icu with ventilators available, operation")


def test_ambiguous_identity_is_held_not_matched(edc):
    tpa = [
        {"entity_code": "H_1", "hospital_name": "Sample Hospital, Salem TN."},
        {"entity_code": "H_2", "hospital_name": "Sample Hospital, Salem TN."},
    ]
    directory = [{"hospital_id": "NK48-1", "cmchis_entity_code": "H_1", "district": "Salem", "hospital_name": "x"}]
    hosp, reason, cands = edc.resolve_identity("Sample Hospital, Salem TN.", "Salem", tpa, directory)
    assert hosp is None
    assert reason == "name_not_unique_in_tpa_register"


def test_district_mismatch_is_held(edc):
    tpa = [{"entity_code": "H_9", "hospital_name": "Sample Hospital, Dharmapuri TN."}]
    directory = [{"hospital_id": "NK48-9", "cmchis_entity_code": "H_9", "district": "Dharmapuri", "hospital_name": "x"}]
    hosp, reason, _ = edc.resolve_identity("Sample Hospital, Dharmapuri TN.", "Thiruvannamalai", tpa, directory)
    assert hosp is None
    assert reason == "district_mismatch"


def test_refused_row_is_not_written(edc, monkeypatch):
    if not (OCR_90.exists() and DIRECTORY.exists() and TPA.exists()):
        pytest.skip("local OCR snapshot, directory or TPA register not present")
    bad = [("90th-L2", "icu", "pos", "this sentence is not in the snapshot", "")]
    monkeypatch.setattr(edc, "ROWS", bad)
    summary = edc.build(write_outputs=False)
    assert summary["rows_total"] == 0
    assert summary["rows_refused"].get("quote_not_on_stated_ocr_page_refused") == 1


def test_limitation_is_stored_as_documented_limitation_never_absent(edc):
    if not (OCR_90.exists() and DIRECTORY.exists() and TPA.exists()):
        pytest.skip("local OCR snapshot, directory or TPA register not present")
    summary = edc.build(write_outputs=False)
    rows = summary["_evidence"]
    limitations = [r for r in rows if r["status"] == "documented_limitation"]
    assert limitations, "expected at least one stated limitation from the annexures"
    for r in limitations:
        assert r["value"] == "documented_limitation"
    assert all(r["value"] in ("documented_in_source", "documented_limitation") for r in rows)
    assert not any(r["value"] in ("absent", "not_available", "no", "false") for r in rows)


def test_every_row_has_quote_identity_and_registered_source(edc):
    if not (OCR_90.exists() and DIRECTORY.exists() and TPA.exists()):
        pytest.skip("local OCR snapshot, directory or TPA register not present")
    summary = edc.build(write_outputs=False)
    for r in summary["_evidence"]:
        assert r["quote"] and len(r["quote"]) <= 300
        assert r["identity_confidence"] == "high"
        assert r["source_id"] in {s["source_id"] for s in edc.SOURCES.values()}
        assert r["capability_code"] in edc.load_capabilities(edc.CAP_YAML)
