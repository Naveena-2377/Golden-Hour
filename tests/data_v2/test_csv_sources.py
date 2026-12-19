"""Tests for data_v2.csv_sources and data_v2.districts (CMCHIS CSV normalization)."""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import pytest

from data_v2 import csv_sources as cs
from data_v2.districts import OFFICIAL_DISTRICTS, normalize_district

REPO = Path(__file__).resolve().parents[2]
RAW_DIR = REPO / "data" / "statewide" / "raw"
CONTRACT = REPO / "docs" / "v2" / "04_DATA_CONTRACT.md"
SCHEMA = REPO / "contracts" / "v2" / "dataset.schema.json"
RAW_FILES = (
    "nk48-hospitals-2026-12-19.csv",
    "speciality-wise-hospitals-2026-12-19.csv",
    "tpa-hospitals-2026-12-19.csv",
)
RAW_PRESENT = all((RAW_DIR / name).exists() for name in RAW_FILES) and (
    RAW_DIR / "manifest.json"
).exists()
requires_raw = pytest.mark.skipif(not RAW_PRESENT, reason="raw CMCHIS CSV inputs absent")

# The 56 raw district spellings observed in the three CSVs (after trimming whitespace).
OBSERVED_DISTRICT_SPELLINGS = (
    "Ariyalur", "COIMBATORE", "Chengalpattu", "Chengalpet", "Chennai", "Coimbatore",
    "Cuddalore", "Dharmapuri", "Dindigul", "ERODE", "Erode", "KALLAKURICHI", "KANCHEEPURAM",
    "KANYAKUMARI", "KRISHNAGIRI", "Kallakurichi", "Kancheepuram", "Kanyakumari", "Karur",
    "Krishnagiri", "MADURAI", "Madurai", "Maiyladuthurai", "Mayiladuthurai", "NAMAKKAL",
    "Nagapattinam", "Namakkal", "Perambalur", "Pudukottai", "RAMANATHAPURAM", "RANIPET",
    "Ramanathapuram", "Ranipet", "SALEM", "SIVAGANGAI", "Salem", "Sivagangai", "TIRUNELVELI",
    "TIRUPPUR", "Tenkasi", "Thanjavur", "The Nilgiris", "Theni", "Tiruchirapalli",
    "Tirunelveli", "Tirupattur", "Tiruppur", "Tiruvallur", "Tiruvannamalai", "Tiruvarur",
    "Tuitcorin", "Tuticorin", "Vellore", "Villupuram", "Virudhunagar", "chengalpattu",
)

NK_HEADER = ",".join(cs.NK48_COLUMNS)


# ---------------------------------------------------------------------------
# Coordinates
# ---------------------------------------------------------------------------


def test_plain_coordinates_accepted_without_cleanup() -> None:
    result = cs.clean_coordinates("12.9709996639099", "80.2091585")
    assert result.reason == "accepted"
    assert result.coordinate == cs.Coordinate(12.9709996639099, 80.2091585)


def test_space_and_hemisphere_suffix_before_dot_n_accepted() -> None:
    lat, code, cleaned = cs._clean_axis("11.0002 .N", "lat")
    assert (lat, code, cleaned) == (11.0002, "accepted", True)


def test_dot_n_suffix_without_space_accepted() -> None:
    lat, code, _ = cs._clean_axis("11.0181.N", "lat")
    assert (lat, code) == (11.0181, "accepted")


def test_unrecognised_suffix_rejected() -> None:
    lat, code, _ = cs._clean_axis("11.152589 C'", "lat")
    assert lat is None
    assert code == "unrecognised_suffix"


def test_explicit_hemisphere_pair_accepted() -> None:
    result = cs.clean_coordinates("12.1025968 N", "78.1443076 E")
    assert result.reason == "accepted_after_cleanup"
    assert result.coordinate == cs.Coordinate(12.1025968, 78.1443076)


def test_wrong_hemisphere_rejected() -> None:
    lat, code, _ = cs._clean_axis("12.1 S", "lat")
    assert (lat, code) == (None, "wrong_hemisphere")


def test_trailing_quote_and_period_artefacts_pair_accepted() -> None:
    result = cs.clean_coordinates("12.106527", "78.136139.")
    assert result.reason == "accepted_after_cleanup"
    assert result.coordinate == cs.Coordinate(12.106527, 78.136139)


def test_trailing_apostrophe_is_cleaned_not_guessed() -> None:
    lat, code, cleaned = cs._clean_axis("12.953614'", "lat")
    assert (lat, code, cleaned) == (12.953614, "accepted", True)


@pytest.mark.parametrize("junk", ["-", "--"])
def test_dash_placeholder_rejected(junk: str) -> None:
    result = cs.clean_coordinates(junk, junk)
    assert result.coordinate is None
    assert result.reason == "latitude:placeholder;longitude:placeholder"


def test_blank_coordinates_rejected() -> None:
    result = cs.clean_coordinates("", "")
    assert result.coordinate is None
    assert result.reason == "latitude:blank;longitude:blank"


def test_text_placeholder_rejected_as_non_numeric() -> None:
    result = cs.clean_coordinates("Hospital Closed", "Hospital Closed")
    assert result.reason == "latitude:non_numeric;longitude:non_numeric"


def test_integer_only_rejected() -> None:
    lat, code, _ = cs._clean_axis("12", "lat")
    assert (lat, code) == (None, "integer_only")


def test_multiple_decimal_points_rejected() -> None:
    lat, code, _ = cs._clean_axis("12.52.32.0", "lat")
    assert (lat, code) == (None, "multiple_decimal_points")


@pytest.mark.parametrize(
    ("lat", "lon", "reason"),
    [
        ("28.38", "80.2", "latitude:out_of_bounds"),
        ("12.9", "70.5", "longitude:out_of_bounds"),
        ("8.0", "76.2", None),  # inclusive lower bounds are accepted
        ("13.7", "80.4", None),  # inclusive upper bounds are accepted
        ("13.8", "80.4", "latitude:out_of_bounds"),
    ],
)
def test_tamil_nadu_bounds(lat: str, lon: str, reason: str | None) -> None:
    result = cs.clean_coordinates(lat, lon)
    if reason is None:
        assert result.coordinate is not None
    else:
        assert result.coordinate is None
        assert result.reason == reason


def test_nk48_row_with_lat_lon_swapped_is_not_guessed(tmp_path: Path) -> None:
    path = _write_nk(tmp_path, [("H_1", "Hosp A", "Chennai", "80.2", "13.0")])
    record = cs.parse_nk48(path)[0]
    assert record.coordinates.coordinate is None
    assert record.coordinates.reason == "latitude:out_of_bounds;longitude:out_of_bounds"


# ---------------------------------------------------------------------------
# Districts
# ---------------------------------------------------------------------------


def test_official_district_count_is_38() -> None:
    assert len(OFFICIAL_DISTRICTS) == 38
    assert len(set(OFFICIAL_DISTRICTS)) == 38


def test_observed_spellings_count_is_56() -> None:
    assert len(set(OBSERVED_DISTRICT_SPELLINGS)) == 56


def test_all_56_spellings_map_to_exactly_38_official_names() -> None:
    mapped = set()
    for spelling in OBSERVED_DISTRICT_SPELLINGS:
        canonical, reason = normalize_district(spelling)
        assert reason is None, spelling
        assert canonical is not None, spelling
        mapped.add(canonical)
    assert mapped == set(OFFICIAL_DISTRICTS)


def test_trailing_space_spellings_map() -> None:
    for spelling in ("Dharmapuri ", "Madurai ", "Tirunelveli ", "Tiruvannamalai "):
        assert normalize_district(spelling)[0] is not None


def test_unknown_spelling_returns_none_with_reason() -> None:
    assert normalize_district("Gotham") == (None, "unknown_district_spelling")


def test_blank_district_returns_none_with_reason() -> None:
    assert normalize_district("  ") == (None, "blank_district")


# ---------------------------------------------------------------------------
# Flags, categorical mapping and identity helpers
# ---------------------------------------------------------------------------


def test_tpa_flag_count_is_40_and_matches_header_layout() -> None:
    assert len(cs.TPA_FLAG_COLUMNS) == 40
    assert len(set(cs.TPA_FLAG_COLUMNS)) == 40
    assert len(cs.TPA_COLUMNS) == 54


def test_tpa_flags_match_contract_section_4_and_schema() -> None:
    text = CONTRACT.read_text(encoding="utf-8")
    section = text.split("### All 40 exact TPA specialty/procedure columns", 1)[1]
    listed = re.search(r"`([^\n]*bariatric_surgery[^\n]*)`", section)
    assert listed is not None
    contract_flags = re.findall(r"`([a-z_]+)`", "`" + listed.group(1) + "`")
    assert contract_flags == list(cs.TPA_FLAG_COLUMNS)
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    enum = schema["$defs"]["schemeSpecialty"]["properties"]["source_flag"]["enum"]
    assert sorted(enum) == sorted(cs.TPA_FLAG_COLUMNS)


@requires_raw
def test_tpa_header_flags_match_module_constant() -> None:
    with (RAW_DIR / "tpa-hospitals-2026-12-19.csv").open(encoding="utf-8-sig", newline="") as fh:
        header = next(csv.reader(fh))
    assert tuple(header) == cs.TPA_COLUMNS


def test_ownership_mapping() -> None:
    assert cs.ownership_from_directorate("Govt") == "gov"
    assert cs.ownership_from_directorate("PVT") == "private"
    assert cs.ownership_from_directorate("") == "unknown"


def test_speciality_mapping_keeps_non_single_multi_values_as_other() -> None:
    assert cs.speciality_type_from_single_multi("Single") == "single"
    assert cs.speciality_type_from_single_multi("multi") == "multi"
    assert cs.speciality_type_from_single_multi("Multiple") == "multi"
    assert cs.speciality_type_from_single_multi("PVT-STANDALONE") == "other"
    assert cs.speciality_type_from_single_multi("") == "unknown"


def test_facility_type_only_when_stated() -> None:
    assert cs.facility_type_from_subentity("UPHC") == "uphc"
    assert cs.facility_type_from_subentity("Sub-district Hospital") == "sub_district_hospital"
    assert cs.facility_type_from_subentity("Private") == "unknown"
    assert cs.facility_type_from_subentity("Pvt Standalone DC") == "unknown"


def test_pincode_extraction_requires_single_tamil_nadu_pin() -> None:
    assert cs.pincode_from_address("No.17, Collector Campus, Ariyalur - 621704") == (
        "621704",
        None,
    )
    assert cs.pincode_from_address("Plot 12, Main Road") == (None, "no_pincode")
    # 110001 is outside the Tamil Nadu PIN range, so only 621704 counts.
    assert cs.pincode_from_address("Lane 110001 x 621704") == ("621704", None)
    assert cs.pincode_from_address("Road 600001 or 600002") == (None, "ambiguous_pincode")


def test_name_key_ignores_case_punctuation_tn_and_district_words() -> None:
    assert cs.name_key("Govt Hospital, Kuthalam, Nagapattinam TN.") == cs.name_key(
        "govt hospital kuthalam mayiladuthurai tn"
    )
    assert cs.name_key("Govt. Head Qrtrs Hospital") != cs.name_key("Govt Head Quarters Hospital")


def _write_nk(tmp_path: Path, rows: list[tuple[str, str, str, str, str]]) -> Path:
    """Write a small NK-48 style CSV. Each row: (code, name, district, lat, lon)."""
    path = tmp_path / "nk.csv"
    lines = [NK_HEADER]
    for index, (code, name, district, lat, lon) in enumerate(rows, start=1):
        values = {column: "" for column in cs.NK48_COLUMNS}
        values.update(
            id=str(index), s_no=str(index), tpa="MA", entity_code=code, hospital_name=name,
            district=district, directorate="Pvt", level="Level 1", latitude=lat, longitude=lon,
        )
        lines.append(",".join(f'"{values[c]}"' for c in cs.NK48_COLUMNS))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_duplicate_entity_code_with_different_names_is_not_merged(tmp_path: Path) -> None:
    path = _write_nk(
        tmp_path,
        [
            ("H_21147", "Govt Hospital Panruti, Cuddalore TN.", "Cuddalore", "11.8", "79.5"),
            ("H_21147", "Govt Hospital Tittakudi, Cuddalore TN.", "Cuddalore", "11.4", "79.0"),
        ],
    )
    records = cs.parse_nk48(path)
    groups, conflicts = cs.partition_identity(list(records))
    assert len(groups) == 2
    assert conflicts == ["name_mismatch"]


def test_same_name_and_district_are_merged(tmp_path: Path) -> None:
    path = _write_nk(
        tmp_path,
        [
            ("H_9", "Test Hospital, Chennai TN.", "Chennai", "13.0", "80.2"),
            ("H_9", "Test Hospital Chennai", "Chennai", "", ""),
        ],
    )
    groups, conflicts = cs.partition_identity(list(cs.parse_nk48(path)))
    assert len(groups) == 1
    assert conflicts == []


def test_entity_code_whitespace_is_trimmed(tmp_path: Path) -> None:
    path = _write_nk(tmp_path, [(" H_77\xa0", "Test Hospital", "Chennai", "13.0", "80.2")])
    assert cs.parse_nk48(path)[0].entity_code == "H_77"


# ---------------------------------------------------------------------------
# Integration against the raw inputs (skipped when absent)
# ---------------------------------------------------------------------------


@requires_raw
def test_manifest_checksums_match_raw_files() -> None:
    sources, _ = cs.build_source_records(RAW_DIR)
    assert [s["source_id"] for s in sources] == [
        "cmchis_nk48_csv", "cmchis_speciality_csv", "cmchis_empanelment_csv",
    ]
    for source in sources:
        assert cs.sha256_file(RAW_DIR / source["filename"]) == source["sha256"]
        assert source["access_terms"] is None
        assert source["source_kind"] == "scheme_directory"


@requires_raw
def test_row_counts_and_entity_code_union() -> None:
    nk = cs.parse_nk48(RAW_DIR / RAW_FILES[0])
    sp = cs.parse_speciality(RAW_DIR / RAW_FILES[1])
    tp = cs.parse_tpa(RAW_DIR / RAW_FILES[2])
    assert (len(nk), len(sp), len(tp)) == (773, 1835, 2168)
    raw_union = {r.raw["entity_code"] for r in [*nk, *sp, *tp]}
    assert len(raw_union) == 2576
    trimmed_union = {cs._entity_code(r.raw) for r in [*nk, *sp, *tp]}
    assert len(trimmed_union) == 2520


@requires_raw
def test_release_parts_reconcile_and_h21147_review_pending() -> None:
    parts = cs.build_csv_parts(RAW_DIR)
    stats = parts.stats
    assert stats["rows"] == {"nk48": 773, "speciality": 1835, "tpa": 2168}
    assert stats["excluded_rows"] == 1
    assert stats["entity_codes_valid"] == 2519
    identity = stats["identity"]
    assert identity["single_record"] + identity["merged"] + identity["separate"] == 2519
    assert identity["review_entries"] == identity["separate"]
    assert stats["scheme_specialty_records"] == 2168 * 40
    assert stats["coordinates"]["accepted"] + stats["coordinates"]["rejected"] == 773

    reviews = {r["review_id"]: r for r in parts.identity_review}
    review = reviews["idrev-h_21147"]
    assert review["status"] == "pending"
    assert len(review["candidate_hospital_ids"]) == 2
    hospitals = {h["hospital_id"]: h for h in parts.hospitals}
    for hospital_id in review["candidate_hospital_ids"]:
        assert hospitals[hospital_id]["identity_match_status"] == "review_required"


@requires_raw
def test_hospital_records_match_schema_and_reference_evidence() -> None:
    parts = cs.build_csv_parts(RAW_DIR)
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    hospital_keys = set(schema["$defs"]["hospital"]["properties"])
    assert set(schema["$defs"]["hospital"]["required"]) == hospital_keys
    evidence_ids = {e["evidence_id"] for e in parts.evidence}
    assert len(evidence_ids) == len(parts.evidence)
    hospital_ids = [h["hospital_id"] for h in parts.hospitals]
    assert len(set(hospital_ids)) == len(hospital_ids)
    for hospital in parts.hospitals:
        assert set(hospital) == hospital_keys
        assert set(hospital["evidence_ids"]) <= evidence_ids
        assert hospital["availability"] == []
        assert hospital["district"] in OFFICIAL_DISTRICTS or hospital["district"] is None
        if hospital["coordinates"] is not None:
            assert 8.0 <= hospital["coordinates"]["lat"] <= 13.7
            assert 76.2 <= hospital["coordinates"]["lon"] <= 80.4
    for item in parts.evidence:
        assert item["verification"] == "documented"
        assert item["source_data_date"] is None
        assert item["source_row_number"] >= 1
