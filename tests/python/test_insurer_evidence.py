"""Tests for scripts/v2/extract_insurer_evidence.py.

Rules under test: a row needs a verbatim quote that is a substring of the saved page text; ambiguous
identity is refused; a field outside config/v2/capabilities.yaml is never written as a capability;
licence status is always present; a fabricated quote fails. Synthetic inputs run without the PDFs.
Run with SERVICE_MODE=mock. The real-output test skips when the local outputs are absent.
"""

from __future__ import annotations

import csv
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "v2" / "extract_insurer_evidence.py"
ENRICHED = ROOT / "data" / "statewide" / "enriched"
TEXT_DIR = ROOT / "data" / "statewide" / "raw" / "bulk" / "insurer_text"


def _load():
    spec = importlib.util.spec_from_file_location("extract_insurer_evidence", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ex = _load()
SOURCE = {"source_id": "test_source", "file": "x.pdf", "date": "2024-03"}
VOCAB = {"icu", "cardiology", "critical_care", "emergency_department"}


def _h(name, district, rid, origin="release"):
    return {"release_hospital_id": rid, "name": name, "district": district, "origin": origin,
            "name_norm": ex._norm(name), "district_norm": ex._norm(district)}


def _pages(text: str):
    return ex.load_pages("=== PAGE 1 ===\n" + text + "\n")


def test_quote_not_in_saved_text_is_refused():
    text = "Sample General Hospital, Salem, Tamil Nadu, ICU beds 12\n"
    pages = _pages(text)
    accepted = [{"page": 1, "quote": "Sample General Hospital, Salem, Tamil Nadu, ICU beds 99",
                 "release_hospital_id": "H1", "confidence": "high"}]
    ev, num, _, refused = ex.build_rows(accepted, pages, SOURCE, VOCAB)
    assert ev == [] and num == []
    assert len(refused) == 1


def test_ambiguous_identity_is_refused_and_listed_for_review():
    hospitals = [_h("Sample General Hospital", "Salem", "H1"), _h("Sample General Hospital", "Salem", "H2")]
    pages = _pages("Sample General Hospital Salem ICU 10\n")
    accepted, review = ex.find_identity(pages, hospitals, "test_source")
    assert accepted == []
    assert any("ambiguous" in r["reason"] for r in review)


def test_unique_identity_is_accepted_with_high_confidence():
    hospitals = [_h("Sample General Hospital", "Salem", "H1")]
    pages = _pages("Sample General Hospital Salem ICU 10\n")
    accepted, review = ex.find_identity(pages, hospitals, "test_source")
    assert len(accepted) == 1 and accepted[0]["confidence"] == "high"
    assert review == []


def test_name_without_matching_district_goes_to_review_not_accepted():
    hospitals = [_h("Sample General Hospital", "Salem", "H1")]
    pages = _pages("Sample General Hospital Madurai ICU 10\n")
    accepted, review = ex.find_identity(pages, hospitals, "test_source")
    assert accepted == []
    assert review and "without district" in review[0]["reason"]


def test_field_outside_vocabulary_is_not_written_as_capability():
    hospitals = [_h("Sample General Hospital", "Salem", "H1")]
    line = "Sample General Hospital Salem ICU beds 10"
    pages = _pages(line + "\n")
    accepted, _ = ex.find_identity(pages, hospitals, "test_source")
    ev, num, unmapped, _ = ex.build_rows(accepted, pages, SOURCE, {"cardiology"})  # no 'icu' in vocab
    assert all(r["capability_code"] != "icu" for r in ev)
    assert any(u["term"] == "icu" for u in unmapped)
    assert [r["numeric_field"] for r in num] == ["icu_beds_total"]  # counts stay in numeric list


def test_accreditation_has_no_vocabulary_code_and_is_reported_not_written():
    hospitals = [_h("Sample General Hospital", "Salem", "H1")]
    line = "Sample General Hospital Salem NABH accredited"
    pages = _pages(line + "\n")
    accepted, _ = ex.find_identity(pages, hospitals, "test_source")
    ev, _, unmapped, _ = ex.build_rows(accepted, pages, SOURCE, VOCAB)
    assert ev == []
    assert any(u["term"] == "accreditation" for u in unmapped)


def test_licence_status_is_always_present_on_rows():
    hospitals = [_h("Sample General Hospital", "Salem", "H1")]
    line = "Sample General Hospital Salem ICU beds 10 Cardiology"
    pages = _pages(line + "\n")
    accepted, _ = ex.find_identity(pages, hospitals, "test_source")
    ev, num, _, _ = ex.build_rows(accepted, pages, SOURCE, VOCAB)
    assert ev and num
    for r in ev + num:
        assert r["licence_status"] == ex.LICENCE_STATUS
        assert r["quote"] in line


def test_fabricated_quote_fails_verification():
    saved = "=== PAGE 1 ===\nSample General Hospital, Salem, ICU beds 12\n"
    page_text = dict(ex.load_pages(saved))[1]
    assert ex.verify_quote("Sample General Hospital, Salem, ICU beds 12", page_text)
    assert not ex.verify_quote("Sample General Hospital, Salem, ICU beds 120", page_text)
    assert not ex.verify_quote("x" * (ex.MAX_QUOTE + 1), "x" * (ex.MAX_QUOTE + 1))


def test_real_outputs_quotes_are_substrings_of_saved_text():
    evid = ENRICHED / "insurer_evidence.csv"
    if not evid.exists():
        pytest.skip("insurer_evidence.csv absent (local, git-ignored); run scripts/v2/extract_insurer_evidence.py")
    with evid.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        assert r["licence_status"] == ex.LICENCE_STATUS
        assert len(r["quote"]) <= ex.MAX_QUOTE
        src_text = (TEXT_DIR / f"{Path(next(s['file'] for s in ex.SOURCES if s['source_id'] == r['source_id'])).stem}.txt")
        page_no = int(r["source_locator"].split()[-1])
        page_text = dict(ex.load_pages(src_text.read_text(encoding="utf-8")))[page_no]
        assert r["quote"] in page_text
