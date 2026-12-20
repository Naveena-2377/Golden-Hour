"""Tests for the statewide-001 statewide release: linkage rules, schema validation, integrity, leakage.

Unit tests below run without the raw inputs. Tests that build or read the release need the raw
CMCHIS CSVs and registry PDFs under ``data/statewide/raw/`` and skip cleanly when they are absent.
The release is built once per module (registry extraction and the JSON Schema pass dominate the
runtime; the whole module stays under the 90 s budget).
"""

from __future__ import annotations

import copy
import csv
import io
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from data_v2.districts import OFFICIAL_DISTRICTS
from data_v2.pdf_registry import Entry, RegistryRecord
from data_v2.registry_link import (
    attach_registry_claims,
    facility_type_from_registry,
    link_registry,
    referral_eligible,
    registry_district,
    registry_pincode,
)
from data_v2.release_validation import (
    check_database,
    contact_hits,
    db_contact_hits,
    reference_problems,
    scrub_contact_numbers,
    validate_document,
)

REPO = Path(__file__).resolve().parents[2]
RAW_DIR = REPO / "data" / "statewide" / "raw"
RAW_CSVS = (
    "nk48-hospitals-2026-12-19.csv",
    "speciality-wise-hospitals-2026-12-19.csv",
    "tpa-hospitals-2026-12-19.csv",
)
RAW_PDFS = (
    "tamil page1 data_with date.pdf",
    "tamil page2_with_date.pdf",
    "tamil page3_with_date.pdf",
    "tamil page4_with_date.pdf",
    "tamil page5_with_date.pdf",
    "tamil page6_with_date.pdf",
)
RAW_PRESENT = (RAW_DIR / "manifest.json").exists() and all(
    (RAW_DIR / name).exists() for name in (*RAW_CSVS, *RAW_PDFS)
)
requires_raw = pytest.mark.skipif(not RAW_PRESENT, reason="raw CMCHIS CSV / registry inputs absent")


def _record(
    part: int = 1,
    serial: int = 1,
    name: str = "SAMPLE HOSPITAL",
    address: str = "1 MAIN ROAD, SALEM, Salem, 636001",
    inspection: str | None = "Verified",
    type_text: str = "Hospital",
    specify: str = "Multi Speciality Services",
) -> RegistryRecord:
    return RegistryRecord(
        part=part,
        page=1,
        serial=serial,
        name=name,
        inspection_status=inspection,
        address=address,
        pincode=None,
        sector="Private Sector",
        system_of_medicine="Allopathic",
        system_of_medicine_specify="",
        entries=[Entry(type_text, specify, 10, "01-02-2020")],
    )


def _hospital(hid: str, name: str, district: str, pincode: str | None = None,
              status: str = "resolved") -> dict[str, Any]:
    return {
        "hospital_id": hid,
        "name": {"en": name, "ta": None},
        "alternate_names": [],
        "district": district,
        "pincode": pincode,
        "address": None,
        "coordinates": None,
        "ownership": "unknown",
        "facility_type": "unknown",
        "facility_type_raw": None,
        "speciality_type": "unknown",
        "system_of_medicine": "unknown",
        "system_of_medicine_raw": None,
        "registration_status": "unknown",
        "registration_applied_date": None,
        "identity_match_status": status,
        "conflicting_fields": [],
        "missing_fields": ["registration_status", "system_of_medicine", "facility_type"],
        "evidence_ids": [],
        "field_evidence": [],
    }


SOURCES = {1: "mohfw_ce_part1"}
RETRIEVED = {"mohfw_ce_part1": "2026-12-19T00:00:00Z"}


# ---------------------------------------------------------------------------
# Registry address parsing (no raw data needed)
# ---------------------------------------------------------------------------


def test_district_from_comma_segment_with_spacing_noise() -> None:
    assert registry_district("12, MAIN ROAD,Mayiladut hurai,609001") == (
        "Mayiladuthurai", "comma_segment")
    assert registry_district("4/34 Main road,Tambaram,Chengalp attu,600100")[0] == "Chengalpattu"


def test_district_alias_and_explicit_district_word() -> None:
    assert registry_district("Shop 3, Trichy Road, Tiruchirappalli")[0] == "Tiruchirappalli"
    assert registry_district("Old Town, Mayiladuthurai District Dharmapuri Main Road")[0] == (
        "Mayiladuthurai")


def test_district_conflicting_names_are_not_guessed() -> None:
    assert registry_district(",Namakkal,Namakkal,637001 Some road,CUDDALORE") == (
        None, "ambiguous_segments")
    assert registry_district("NO.2342,Trichy Road")[0] == "Tiruchirappalli"
    assert registry_district("178/4 pallivasal street") == (None, "no_district_name")


def test_pincode_accepts_printed_space_and_rejects_ambiguity() -> None:
    assert registry_pincode("Cuddalore,607 001") == ("607001", "accepted")
    assert registry_pincode("A,600028 and B,600029") == (None, "ambiguous_pincode")
    assert registry_pincode("no code here") == (None, "no_pincode")


@pytest.mark.parametrize(
    ("type_text", "specify", "expected"),
    [
        ("Hospital", "Multi Speciality Services", "hospital"),
        ("Hospital", "Maternity Home", "maternity_home"),
        ("Hospital", "Nursing Home", "nursing_home"),
        ("Clinic", "Single Practitioner", "clinic"),
        ("Centre", "Primary Health Centre", "phc"),
        ("Centre", "Clinical Laboratory", "laboratory"),
        ("Centre", "Clinical lab cum Radiograph", "diagnostic_centre"),
        ("Centre", "Physiotherapy Centre", "other"),
        ("", "", "unknown"),
        ("wPMk", "KGaw", "unknown"),
    ],
)
def test_registry_type_mapping(type_text: str, specify: str, expected: str) -> None:
    assert facility_type_from_registry(type_text, specify) == expected


def test_contact_scrub_removes_phone_keeps_codes_and_hashes() -> None:
    text = "Highcourt campus 044-253012, PIN 625001, sha c2380819724c3a7cc0eb8"
    scrubbed, removed = scrub_contact_numbers(text)
    assert removed == 1
    assert "044-253012" not in scrubbed
    assert "625001" in scrubbed and "c2380819724c3a7cc0eb8" in scrubbed
    assert contact_hits("call 9876543210") and not contact_hits("2026-06-25 12:31:23")


# ---------------------------------------------------------------------------
# Linkage decisions (synthetic inputs)
# ---------------------------------------------------------------------------


def _link(hospitals: list[dict[str, Any]], records: list[RegistryRecord]):
    return link_registry(hospitals, records, SOURCES, RETRIEVED)


def test_single_name_district_match_becomes_claim_not_new_hospital() -> None:
    hospitals = [_hospital("cmchis-h_1", "Sample Hospital", "Salem")]
    link = _link(hospitals, [_record(name="SAMPLE HOSPITAL")])
    assert link.stats["matched"] == 1 and link.stats["ambiguous"] == 0
    assert link.facilities == []
    attach_registry_claims(hospitals[0], link.matches["cmchis-h_1"])
    assert hospitals[0]["registration_status"] == "verified"
    assert hospitals[0]["system_of_medicine"] == "allopathic"
    assert hospitals[0]["registration_applied_date"] == "2020-02-01"
    assert hospitals[0]["facility_type"] == "hospital"
    assert "registration_status" not in hospitals[0]["missing_fields"]
    # Demo flag: resolved identity, hospital-family type and a verified registry status.
    assert referral_eligible(hospitals[0]) is True


def test_several_compatible_candidates_go_to_identity_review_not_merged() -> None:
    hospitals = [
        _hospital("cmchis-h_2-1", "Sample Hospital", "Salem"),
        _hospital("cmchis-h_2-2", "Sample Hospital", "Salem"),
    ]
    link = _link(hospitals, [_record()])
    assert link.stats["ambiguous"] == 1 and link.matches == {}
    review = link.review_entries[0]
    assert review["status"] == "pending"
    assert review["candidate_hospital_ids"] == ["cmchis-h_2-1", "cmchis-h_2-2"]
    assert link.facilities[0]["linkage_status"] == "ambiguous"
    assert link.facilities[0]["is_hospital"] is True


def test_pincode_conflict_blocks_match_and_blank_name_is_unmatched() -> None:
    hospitals = [_hospital("cmchis-h_3", "Sample Hospital", "Salem", pincode="636002")]
    link = _link(hospitals, [_record(address="1 Road, Salem, 636001"), _record(serial=2, name=" ")])
    assert link.stats["matched"] == 0
    assert link.stats["unmatched_by_reason"] == {"blank_name": 1, "pincode_conflict": 1}


def test_unmatched_registry_facility_is_never_referral_eligible() -> None:
    link = _link([], [_record(type_text="Clinic", specify="Consulting Room")])
    facility = link.facilities[0]
    assert facility["linkage_status"] == "unmatched"
    assert facility["is_hospital"] is False
    assert facility["facility_type"] == "clinic"


def test_review_required_identity_is_not_a_clean_match() -> None:
    hospitals = [_hospital("cmchis-h_4-1", "Sample Hospital", "Salem", status="review_required")]
    link = _link(hospitals, [_record()])
    assert link.stats["matched"] == 0 and link.stats["ambiguous"] == 1


def test_registry_evidence_carries_no_contact_fields() -> None:
    link = _link([], [_record(name="SAMPLE HOSPITAL")])
    claim = link.evidence_rows[0]["claim"]
    assert contact_hits(claim) == []
    assert link.evidence_rows[0]["source_page_number"] == 1
    assert link.evidence_rows[0]["source_row_number"] is None


def test_validate_document_rejects_a_bad_hospital() -> None:
    doc = {
        "schema_version": "2.0.0", "dataset_version": "statewide-001",
        "generated_at": "2026-12-19T00:00:00Z", "source_cutoff": None, "state": "Tamil Nadu",
        "demo": True, "synthetic": False, "sources": [], "evidence": [],
        "capability_catalog": [], "hospitals": [], "blood_centres": [], "identity_review": [],
    }
    validate_document(doc)
    broken = copy.deepcopy(doc)
    broken["schema_version"] = "1.0.0"
    with pytest.raises(ValueError):
        validate_document(broken)


# ---------------------------------------------------------------------------
# Built release (raw inputs required; module-scoped build)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    if not RAW_PRESENT:
        pytest.skip("raw inputs absent")
    from data_v2.release import DEFAULT_GENERATED_AT, build_release, write_release

    out = tmp_path_factory.mktemp("statewide-001")
    data = build_release(RAW_DIR, DEFAULT_GENERATED_AT)
    manifest = write_release(data, out, validate_schema=False)
    document = json.loads((out / "tamil_nadu_hospitals.json").read_text(encoding="utf-8"))
    return {"dir": out, "manifest": manifest, "document": document, "data": data}


@requires_raw
def test_export_validates_against_schema(built: dict[str, Any]) -> None:
    document = built["document"]
    validate_document(document)  # JSON Schema 2020-12 with format checking
    assert document["demo"] is False and document["synthetic"] is False
    assert document["dataset_version"] == "statewide-001"
    assert document["schema_version"] == "2.0.0"
    assert document["blood_centres"] == []
    assert all(h["availability"] == [] for h in document["hospitals"])
    assert all(h["operational_status"] == "unknown" for h in document["hospitals"])


@requires_raw
def test_references_evidence_sources_and_hospitals_resolve(built: dict[str, Any]) -> None:
    assert reference_problems(built["document"]) == []
    db = built["dir"] / "tamil_nadu_hospitals.db"
    result = check_database(db)
    assert result["foreign_key_violations"] == 0
    assert result["integrity_check"] == ["ok"]
    assert result["hospitals"] == len(built["document"]["hospitals"])


@requires_raw
def test_database_has_required_indexes_and_districts(built: dict[str, Any]) -> None:
    result = check_database(built["dir"] / "tamil_nadu_hospitals.db")
    indexes = set(result["indexes"])
    for name in ("ix_hospital_district", "ix_hospital_facility_type",
                 "ix_hospital_capability_code", "ix_evidence_source", "ix_contact_kind",
                 "ix_scheme_specialty_source"):
        assert name in indexes, name
    assert result["districts"] == len(OFFICIAL_DISTRICTS) == 38


@requires_raw
def test_district_coverage_has_38_rows(built: dict[str, Any]) -> None:
    report = (built["dir"] / "data_quality_report.md").read_text(encoding="utf-8")
    section = report.split("## 2. Coverage by district", 1)[1].split("## 3.", 1)[0]
    rows = [line.split("|")[1].strip() for line in section.splitlines()
            if line.startswith("| ") and not line.startswith("| District")
            and not line.startswith("|---")]
    official_rows = [r for r in rows if r in OFFICIAL_DISTRICTS]
    assert sorted(official_rows) == sorted(OFFICIAL_DISTRICTS)
    assert len(official_rows) == 38
    for name in OFFICIAL_DISTRICTS:
        assert name in report


@requires_raw
def test_no_contact_leakage_in_any_output(built: dict[str, Any]) -> None:
    out = built["dir"]
    hits: list[str] = []
    for name in ("tamil_nadu_hospitals.json", "tamil_nadu_hospitals.csv",
                 "data_quality_report.md", "manifest.json"):
        hits += [f"{name}: {h}" for h in contact_hits((out / name).read_text(encoding="utf-8"))]
    hits += db_contact_hits(out / "tamil_nadu_hospitals.db")
    assert hits == []


@requires_raw
def test_no_registry_contact_columns_in_database(built: dict[str, Any]) -> None:
    connection = sqlite3.connect(str(built["dir"] / "tamil_nadu_hospitals.db"))
    try:
        tables = [r[0] for r in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")]
        columns = {
            f"{t}.{c[1]}".lower()
            for t in tables
            for c in connection.execute(f'PRAGMA table_info("{t}")')
        }
    finally:
        connection.close()
    forbidden = [c for c in columns if re.search(r"mobile|email|e_mail|phone", c)
                 and not c.endswith("phone_verified")]
    assert forbidden == []


@requires_raw
def test_csv_projection_one_row_per_hospital(built: dict[str, Any]) -> None:
    text = (built["dir"] / "tamil_nadu_hospitals.csv").read_text(encoding="utf-8")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert len(rows) == len(built["document"]["hospitals"])
    assert len({r["hospital_id"] for r in rows}) == len(rows)
    json.loads(rows[0]["evidence_ids"])  # arrays are JSON text


@requires_raw
def test_manifest_hashes_match_files(built: dict[str, Any]) -> None:
    import hashlib

    for asset in built["manifest"]["assets"]:
        path = built["dir"] / asset["name"]
        assert path.stat().st_size == asset["bytes"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == asset["sha256"]
    assert built["manifest"]["generated_at"] == "2026-12-19T00:00:00Z"
    assert built["manifest"]["counts"]["hospitals"] == len(built["document"]["hospitals"])


def test_default_generated_at_is_fixed() -> None:
    from data_v2.release import DEFAULT_GENERATED_AT

    assert DEFAULT_GENERATED_AT == "2026-12-19T00:00:00Z"

