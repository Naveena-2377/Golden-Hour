"""M1 Phase 2 regression tests: provenance, NK48 curation, calibrated corridor,
reachability evidence, human verification report, clinical packet, i18n parity,
legal/data-quality artefacts and unchanged draft/verification gates.
"""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import itertools
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import pytest
from pyproj import Transformer

from pipeline import corridor, ingest
from pipeline._common import ROOT

SCHEMA = ROOT / "db" / "schema.sql"
NEW_DOC_KEYS = {"go46_2022", "fsr_nh4_2011", "eoi_ro_chennai_2018", "nk48_directory_api"}
PUBLIC_URLS = {
    "go46_2022": "https://cms.tn.gov.in/cms_migrated/document/GO/hfw_e_46_2022.pdf",
    "fsr_nh4_2011": "https://nhai.gov.in/nhai/Doc/10Mar11/Feasibility%20Report.pdf",
    "eoi_ro_chennai_2018": "https://nhai.gov.in/nhai/sites/default/files/tender/OtherDocuments/2_EOI-HWNMini_Toilet_ROChennai__1_.pdf",
    "nk48_directory_api": "https://chtn.cmchistn.com/api/v1/nk48-hospitals/?json=true",
}


def _csv(path: str | Path) -> list[dict[str, str]]:
    with Path(path).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _json(path: str | Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_manifest_phase2_provenance_hashes_and_date_semantics() -> None:
    manifest = _json(ROOT / "data" / "raw" / "manifest.json")
    documents = manifest["documents"]
    assert len(documents) == 12
    by_key = {doc["key"]: doc for doc in documents}
    assert len(by_key) == 12
    assert len(manifest["curated_sources"]) == 1
    assert manifest["generated_on"] == "2026-12-19"
    assert manifest["phase2_retrieval_date"] == "2026-12-19"
    semantics = manifest["date_semantics"]
    for key in (
        "retrieval_date",
        "document_date",
        "retrieved_on",
        "source_date (hospitals.csv)",
        "effective_on (designations.csv)",
        "manual_verification_date",
    ):
        assert key in semantics
    assert "not" in semantics["source_date (hospitals.csv)"].lower()

    expected_pages = {
        "go46_2022": 13,
        "fsr_nh4_2011": 242,
        "eoi_ro_chennai_2018": 23,
        "nk48_directory_api": None,
    }
    for key in NEW_DOC_KEYS:
        doc = by_key[key]
        raw = ROOT / doc["raw_path"]
        assert raw.exists()
        assert raw.stat().st_size == doc["bytes"]
        assert _sha(raw) == doc["sha256"]
        assert doc["retrieved_on"] == "2026-12-19"
        assert doc["source_url"] == PUBLIC_URLS[key]
        assert doc["pages"] == expected_pages[key]
        assert doc["db_source_name"]
        assert doc["relevant_pages"]
    assert by_key["nk48_directory_api"]["records"] == 773
    assert by_key["nk48_directory_api"]["document_date"].startswith("API record")
    assert by_key["go46_2022"]["document_date"] == "2022-02-03"
    assert "2011" in by_key["fsr_nh4_2011"]["document_date"]
    assert "2018-05-11" in by_key["eoi_ro_chennai_2018"]["document_date"]

    for doc in documents:
        raw = ROOT / doc["raw_path"]
        assert raw.exists()
        assert _sha(raw) == doc["sha256"]
        if doc["key"] in NEW_DOC_KEYS:
            assert doc["retrieved_on"] == "2026-12-19"
        else:
            assert doc["retrieved_on"] == "2026-12-18"

    # Derived and curated artifacts hashes match files on disk.
    derived_paths = {entry["path"] for entry in manifest["derived_artifacts"]}
    assert {
        "data/raw/derived/m1_corridor_calibration.json",
        "data/raw/derived/m1_osrm_reachability_phase2.json",
        "data/raw/derived/nk48_hospitals_clean.csv",
        "data/raw/derived/nk48_active_candidates.csv",
        "data/raw/derived/phase1_hospitals.csv",
        "data/raw/derived/corridor_provisional_phase1.geojson",
    } <= derived_paths
    for entry in manifest["derived_artifacts"]:
        path = ROOT / entry["path"]
        assert path.exists()
        assert _sha(path) == entry["sha256"]
    for entry in manifest["curated_artifacts"]:
        path = ROOT / entry["path"]
        assert path.exists()
        assert _sha(path) == entry["sha256"]


def test_nk48_raw_snapshot_curation_and_anomaly_inventory() -> None:
    snapshot = _json(ROOT / "data" / "raw" / "nk48" / "nk48_hospitals_api_2026-12-19.json")
    raw_rows = snapshot["results"]
    assert snapshot["count"] == 773 and len(raw_rows) == 773
    assert {row["id"] for row in raw_rows} == set(range(1, 774))

    clean = _csv(ROOT / "data" / "raw" / "derived" / "nk48_hospitals_clean.csv")
    excluded = _csv(ROOT / "data" / "raw" / "derived" / "nk48_excluded_rows.csv")
    active = _csv(ROOT / "data" / "raw" / "derived" / "nk48_active_candidates.csv")
    anomalies = _csv(ROOT / "data" / "raw" / "derived" / "nk48_anomaly_inventory.csv")
    summary = _json(ROOT / "data" / "raw" / "derived" / "nk48_selection_summary.json")
    assert len(clean) == 773
    assert len(excluded) == 653
    assert len(active) == 120
    assert len(active) + len(excluded) == len(clean)
    assert len(anomalies) == 169
    counts = summary["counts"]
    assert counts["raw_rows"] == 773
    assert counts["valid_coords"] == 744
    assert counts["invalid_coords"] == 29
    assert counts["target_district_valid"] == 138
    assert counts["target_district_valid_excluded_anomaly"] == 18
    assert counts["active_nk48_rows"] == 120
    assert counts["matched_to_phase1"] == 15
    assert counts["new_hospitals"] == 105
    assert counts["total_curated_hospitals"] == 120
    assert counts["total_designations"] == 135
    assert len(summary["hold_or_excluded_target_district_valid_rows"]) == 18
    assert len(summary["invalid_coordinate_rows"]) == 29
    assert summary["duplicate_entity_codes_in_raw"] == {"H_21147": [453, 454]}

    clean_by_row = {int(row["raw_row"]): row for row in clean}
    # Raw anomalies preserved and transparently handled.
    assert clean_by_row[216]["coord_valid"] == "0"  # blank coordinates
    assert clean_by_row[267]["coord_valid"] == "0"  # out of Tamil Nadu bounds
    assert clean_by_row[300]["coord_valid"] == "0"  # non-decimal coordinate
    assert clean_by_row[453]["duplicate_entity_code_with"] == "454"
    assert clean_by_row[454]["duplicate_entity_code_with"] == "453"
    assert clean_by_row[282]["shared_coordinate_with"] == "283"
    assert clean_by_row[283]["shared_coordinate_with"] == "282"
    assert clean_by_row[575]["shared_coordinate_with"] == "120"
    assert clean_by_row[575]["active_candidate"] == "0"
    assert "shared_identical_coordinate" in clean_by_row[575]["exclusion_reasons"]
    assert clean_by_row[120]["active_candidate"] == "0"
    # District normalisation variants preserved in raw column, normalized in derived.
    assert clean_by_row[216]["district_raw"] == "Chengalpattu"
    assert summary["cleaning_rules"]["target_districts"] == sorted(
        {
            "Chennai",
            "Chengalpattu",
            "Kancheepuram",
            "Tiruvallur",
            "Ranipet",
            "Vellore",
            "Tiruvannamalai",
            "Tirupattur",
        }
    )
    held_rows = {
        int(item["raw_row"])
        for item in summary["hold_or_excluded_target_district_valid_rows"]
    }
    assert held_rows == {210, 252, 204, 248, 294, 202, 203, 575, 276, 279, 347, 282, 283, 360, 361, 398, 722, 418}
    assert held_rows.isdisjoint({int(row["raw_row"]) for row in active})

    # Active selection invariants.
    target_districts = set(summary["cleaning_rules"]["target_districts"])
    coords: set[tuple[str, str]] = set()
    for row in active:
        assert row["coord_valid"] == "1"
        assert row["active_candidate"] == "1"
        assert row["exclusion_reasons"] == ""
        assert row["district_norm"] in target_districts
        assert int(row["precision_lat_digits"]) >= 3
        assert int(row["precision_lon_digits"]) >= 3
        assert float(row["district_median_distance_km"]) <= 45.0
        assert row["ownership"] in {"gov", "private"}
        assert row["level"] in {"1", "2", "3"}
        key = (row["latitude_raw"], row["longitude_raw"])
        assert key not in coords, "active NK48 rows must not share identical coordinates"
        coords.add(key)
        assert row["matched_hospital_id"] or row["proposed_hospital_id"]

    matched = [row for row in active if row["matched_hospital_id"]]
    new = [row for row in active if row["proposed_hospital_id"]]
    assert {row["matched_hospital_id"] for row in matched} == {
        f"H{i:03d}" for i in range(1, 16)
    }
    assert len(matched) == 15 and len(new) == 105
    assert {row["proposed_hospital_id"] for row in new} == {
        f"H{i:03d}" for i in range(16, 121)
    }
    matched_rows = {int(row["raw_row"]): row["matched_hospital_id"] for row in matched}
    assert matched_rows == {
        227: "H001", 222: "H002", 223: "H003", 220: "H004", 221: "H005",
        225: "H006", 704: "H007", 198: "H008", 244: "H009", 247: "H010",
        246: "H011", 572: "H012", 417: "H013", 168: "H014", 169: "H015",
    }
    # Omandurar row 224 is kept separate from H004 and not silently merged.
    row224 = next(row for row in active if int(row["raw_row"]) == 224)
    assert row224["matched_hospital_id"] == ""
    assert row224["proposed_hospital_id"] == "H040"
    assert "nearby_facility_500m" in row224["validation_flags"]
    # Row 226 IOG remains separate from H006 (ICH).
    row226 = next(row for row in active if int(row["raw_row"]) == 226)
    assert row226["proposed_hospital_id"] == "H041"
    assert "nearby_facility_500m" in row226["validation_flags"]


def test_curated_phase2_hospitals_and_separate_designations_remain_draft() -> None:
    hospitals = ingest.load_hospitals()
    designations = ingest.load_designations(
        hospital_ids={row["id"] for row in hospitals}
    )
    assert len(hospitals) == 120
    assert [row["id"] for row in hospitals] == [f"H{i:03d}" for i in range(1, 121)]
    assert all(row["coords_checked"] == 0 for row in hospitals)
    assert all(row["phone_verified"] == 0 for row in hospitals)
    assert all(row["phone"] is None for row in hospitals)
    assert all(row["name_ta"] is None for row in hospitals)
    assert all(7.0 <= row["lat"] <= 14.0 and 76.0 <= row["lon"] <= 81.0 for row in hospitals)
    assert sum(1 for row in hospitals if row["ownership"] == "gov") == 43
    assert sum(1 for row in hospitals if row["ownership"] == "private") == 77
    for row in hospitals:
        if int(row["id"][1:]) <= 15:
            assert row["source_date"] == "2026-12-18"
            assert row["is_emergency"] == 1
        else:
            assert row["source_date"] == "2026-12-19"
            assert row["is_emergency"] == 0
            assert "NK48 official directory API row" in row["source"]
            assert "not map-verified" in row["source"]

    assert len(designations) == 135
    by_hospital: dict[str, list[dict]] = {}
    for row in designations:
        by_hospital.setdefault(row["hospital_id"], []).append(row)
        assert row["order_ref"]
        assert row["source"]
        assert row["level"] in {1, 2, 3}
    assert set(by_hospital) == {f"H{i:03d}" for i in range(1, 121)}
    assert all(len(rows) == 1 for rows in by_hospital.values() if rows[0]["hospital_id"] >= "H016")
    for hid in (f"H{i:03d}" for i in range(1, 16)):
        assert {row["scheme"] for row in by_hospital[hid]} == {"TAEI", "NK48"}
        assert len(by_hospital[hid]) == 2
    # H004 Omandurar: separate TAEI level 2 and NK48 level 1 designations.
    h004 = {row["scheme"]: row for row in by_hospital["H004"]}
    assert h004["TAEI"]["level"] == 2
    assert h004["NK48"]["level"] == 1
    assert "Omandurar" in h004["NK48"]["source"]
    # NK48 effective dates are not stated in the directory snapshot and stay blank.
    nk48 = [row for row in designations if row["scheme"] == "NK48"]
    taei = [row for row in designations if row["scheme"] == "TAEI"]
    assert len(nk48) == 120 and len(taei) == 15
    assert all(row["effective_on"] is None for row in nk48)
    assert all(row["effective_on"] is None for row in taei if row["hospital_id"] in {"H007", "H009", "H011", "H012", "H014", "H015"})
    assert [row["hospital_id"] for row in taei if row["effective_on"] is not None] == [
        "H001", "H002", "H003", "H004", "H005", "H006", "H008", "H010", "H013"
    ]
    # Coordinate conflicts are flagged in the linked NK48 designation source text.
    for hid, fragment in {
        "H005": "3.2 km",
        "H009": "1.9 km",
        "H012": "758 m",
        "H015": "6.9 km",
    }.items():
        source = next(row["source"] for row in by_hospital[hid] if row["scheme"] == "NK48")
        assert fragment in source


def test_calibrated_corridor_geometry_and_preserved_provisional_archive() -> None:
    geojson = _json(ROOT / "data" / "curated" / "corridor.geojson")
    feature = geojson["features"][0]
    props = feature["properties"]
    coords = feature["geometry"]["coordinates"]
    assert feature["geometry"]["type"] == "LineString"
    assert props["id"] == "corridor-x"
    assert props["geometry_status"] == "osrm_calibrated_draft"
    assert len(coords) == 1325
    assert props["km_min"] == pytest.approx(13.8)
    assert props["km_max"] == pytest.approx(107.091)
    assert props["official_chainage_span_km"] == pytest.approx(93.291)
    assert props["geometry_length_m"] == pytest.approx(93187.8, abs=0.5)
    assert props["haversine_length_m"] == pytest.approx(93181.7, abs=0.5)
    assert props["official_span_m"] == pytest.approx(93291.0)
    assert props["length_difference_m"] == pytest.approx(-103.2, abs=0.2)
    assert props["length_difference_pct"] == pytest.approx(-0.111, abs=0.002)
    assert props["calibration"]["mean_spacing_per_official_km_m"] == pytest.approx(998.9, abs=0.2)
    assert props["calibration"]["piecewise_calibration_applied"] is False
    assert props["pim_anchor"]["projected_along_geometry_m"] == pytest.approx(37001.8, abs=1.0)
    assert props["pim_anchor"]["along_geometry_residual_vs_chainage_m"] == pytest.approx(1.8, abs=1.0)
    assert props["pim_anchor"]["difference_from_uniform_m"] == pytest.approx(42.7, abs=1.0)
    assert "NOT an official NHAI alignment" in props["geometry_source"]
    assert "not an official" in " ".join(props["assumptions"]).lower()
    assert props["supersedes"]["provisional_geometry_status"] == "provisional"
    assert props["supersedes"]["provisional_geometry_length_m_stored_haversine"] == pytest.approx(97112.8)

    calibration = _json(ROOT / "data" / "raw" / "derived" / "m1_corridor_calibration.json")
    assert calibration["corridor_id"] == "corridor-x"
    assert calibration["decision"]["regenerate_geometry"] is True
    assert calibration["decision"]["regenerate_demand_points"] is True
    before = calibration["before_phase1_provisional"]
    after = calibration["after_calibrated_raw_osrm"]
    assert before["utm_length_m"] == pytest.approx(97119.9, abs=0.5)
    assert before["length_difference_m"] == pytest.approx(3828.9, abs=0.5)
    assert after["utm_length_m"] == pytest.approx(93187.8, abs=0.5)
    assert after["length_difference_m"] == pytest.approx(-103.2, abs=0.2)
    assert calibration["rejected_synthetic_stub_variant"]["stub_lon_lat"] == [80.16115, 13.061286]
    assert after["anchor_residuals_m"]["nhai_pim_wayside_site"]["residual_m"] == pytest.approx(1.8, abs=1.0)
    assert after["anchor_residuals_m"]["nemili_toll_plaza"]["residual_m"] == pytest.approx(-71.9, abs=1.0)
    assert after["anchor_residuals_m"]["walajapet_toll_plaza"]["residual_m"] == pytest.approx(-54.6, abs=1.0)
    assert after["anchor_residuals_m"]["fsr_walajapet_nh46_junction"]["residual_m"] == pytest.approx(-213.8, abs=1.0)

    provisional = _json(ROOT / "data" / "raw" / "derived" / "corridor_provisional_phase1.geojson")
    assert len(provisional["features"][0]["geometry"]["coordinates"]) == 1401
    assert provisional["features"][0]["properties"]["geometry_length_m"] == pytest.approx(97112.8)
    assert _sha(ROOT / "data" / "raw" / "derived" / "corridor_provisional_phase1.geojson") != _sha(
        ROOT / "data" / "curated" / "corridor.geojson"
    )

    # Config keeps corridor-x and marks the draft calibration (no rename).
    corridor_yaml = (ROOT / "config" / "corridor.yaml").read_text(encoding="utf-8")
    assert "id: corridor-x" in corridor_yaml
    assert "OSRM-calibrated draft" in corridor_yaml

    definition = corridor.load_corridor_definition()
    points = corridor.build_demand_points(
        definition, corridor.normalise_geojson_linestring(json.dumps(geojson))
    )
    assert len(points) == 188
    assert all(point["black_spot"] is None for point in points)
    assert points[0]["id"] == "P0140F" and points[-1]["id"] == "P1070R"
    assert points[0]["lon"] > points[-2]["lon"]
    _, cumulative = corridor._utm_lengths(coords)
    assert cumulative[-1] / (107.091 - 13.8) == pytest.approx(998.9, abs=0.2)
    # PIM anchor independent linear-mapping check using UTM 44N projection.
    transformer = Transformer.from_crs("EPSG:4326", "EPSG:32644", always_xy=True)
    px, py = transformer.transform(79.8744, 12.9219)
    utm_points = [transformer.transform(float(lon), float(lat)) for lon, lat in coords]
    best = None
    for index, (first, second) in enumerate(itertools.pairwise(utm_points)):
        dx, dy = second[0] - first[0], second[1] - first[1]
        seg_sq = dx * dx + dy * dy
        t = max(0.0, min(1.0, ((px - first[0]) * dx + (py - first[1]) * dy) / seg_sq)) if seg_sq else 0.0
        dist = math.hypot(px - (first[0] + t * dx), py - (first[1] + t * dy))
        s = cumulative[index] + t * math.sqrt(seg_sq)
        if best is None or dist < best[0]:
            best = (dist, s)
    assert best is not None and best[0] < 50.0
    assert best[1] == pytest.approx(37001.8, abs=5.0)

    assert corridor.load_black_spots() == []
    assert not (ROOT / "data" / "raw" / "blackspots.geojson").exists()


def test_phase2_reachability_evidence_for_all_120_draft_hospitals() -> None:
    reach = _json(ROOT / "data" / "raw" / "derived" / "m1_osrm_reachability_phase2.json")
    assert reach["corridor_id"] == "corridor-x"
    assert reach["geometry_sha256"] == _sha(ROOT / "data" / "curated" / "corridor.geojson")
    summary = reach["summary"]
    assert summary["hospitals"] == 120
    assert summary["routes_requested"] == 360
    assert summary["routes_succeeded"] == 360
    assert summary["route_failures"] == 0
    assert summary["hospitals_with_route"] == 120
    assert summary["within_30min_proxy"] == 83
    assert summary["min_minutes"] == pytest.approx(1.7)
    assert summary["median_min_minutes"] == pytest.approx(20.8)
    assert summary["max_minutes"] == pytest.approx(113.0)
    assert reach["failures"] == []
    assert reach["thresholds"]["analysis_proxy_min"] == 30.0
    assert "not" in reach["thresholds"]["note"].lower()
    assert "proxy" in reach["method"].lower()
    assert "not an approved" in reach["method"].lower()
    assert {item["id"] for item in reach["hospitals"]} == {f"H{i:03d}" for i in range(1, 121)}
    for hospital in reach["hospitals"]:
        routes = hospital["routes"]
        assert len({route["point_id"] for route in routes}) == 3
        assert all("osrm_min" in route and "osrm_distance_m" in route for route in routes)
        mins = [route["osrm_min"] for route in routes]
        assert hospital["min_osrm_min"] == min(mins)
        assert hospital["within_30min_proxy"] is (min(mins) <= 30.0)


def test_human_verification_report_covers_all_candidates_and_pending_checks() -> None:
    path = ROOT / "docs" / "m1_hospital_verification.html"
    assert path.exists()
    text = path.read_text(encoding="utf-8")
    hospitals = ingest.load_hospitals()
    assert 'data-status="PENDING"' in text
    assert text.count('class="pending"') == 120
    assert text.count('<article class="card"') == 120
    assert text.count("Google Maps") >= 120 and text.count("OpenStreetMap") >= 120
    for hospital in hospitals:
        hid = hospital["id"]
        assert f'id="hospital-{hid}"' in text
        assert f'data-hospital="{hid}"' in text
        assert f'name="decision-{hid}"' in text
    # Confirm/reject/correct options exist but none is pre-selected/marked.
    assert text.count('value="confirm"') == 120
    assert text.count('value="reject"') == 120
    assert text.count('value="correct"') == 120
    assert "checked" not in re.findall(r'<input[^>]+value="confirm"[^>]*>', text)[0]
    assert text.count("coords_checked=0") >= 1
    assert "PENDING — confirm the point sits on the NH-48 mainline" in text
    assert text.count("PENDING — confirm the point sits on the NH-48 mainline") == 5
    for check_id in (f"RC-{i:02d}" for i in range(1, 11)):
        assert check_id in text
    assert "NOT_RUN" in text
    assert text.count("<strong>NOT_RUN</strong>") == 10
    # Conflict/campus/clinical flags and calibration before/after evidence.
    for fragment in (
        "Omandurar",
        "3.2 km",
        "1.9 km",
        "758 m",
        "6.9 km",
        "paediatric facility",
        "93187.8 m",
        "97112.8 m",
        "synthetic start stub",
        "1,401",
        "NK48 official directory API",
        "2026-12-19",
        "source_date",
        "H016",
        "H120",
    ):
        assert fragment in text
    # Anomaly rows are included and never auto-marked as verified.
    assert "H_21147" in text or "453" in text
    assert text.count("checked") >= 120


def test_clinical_packet_and_20_blank_expected_cases() -> None:
    rules = (ROOT / "config" / "rules.yaml").read_text(encoding="utf-8")
    assert 'version: "0.1-demo"' in rules
    assert "status: draft" in rules and "approved_by: null" in rules and "approved_on: null" in rules

    clinical = (ROOT / "docs" / "clinical_review.md").read_text(encoding="utf-8")
    for fragment in (
        "DRAFT",
        "UNASSIGNED",
        "30-minute",
        "OQ-4",
        "OQ-5",
        "OQ-6",
        "OQ-7",
        "OQ-8",
        "T01",
        "T11",
        "Clinical assumptions",
        "Engineering/data assumptions",
        "not clinically approved",
    ):
        assert fragment.lower() in clinical.lower()
    assert "cases.csv" in clinical

    cases_path = ROOT / "tests" / "field" / "cases.csv"
    assert cases_path.exists()
    with cases_path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == [
            "case_id",
            "description",
            "answers_json",
            "expected_colour",
            "doctor_notes",
        ]
        cases = list(reader)
    assert len(cases) == 20
    assert [case["case_id"] for case in cases] == [f"C{i:02d}" for i in range(1, 21)]
    assert all(case["expected_colour"] == "" for case in cases)
    assert all(case["doctor_notes"] == "" for case in cases)
    assert all("fictional" in case["description"].lower() for case in cases)
    seen_tiles: set[str] = set()
    casualties: set[str] = set()
    awake: set[str] = set()
    breathing: set[str] = set()
    can_walk: set[str] = set()
    signs_counts: list[int] = []
    for case in cases:
        answers = json.loads(case["answers_json"])
        assert isinstance(answers, dict)
        assert set(answers) <= {"casualties", "awake", "breathing", "signs", "canWalk"}
        if "casualties" in answers:
            casualties.add(answers["casualties"])
        if "awake" in answers:
            awake.add(answers["awake"])
        if "breathing" in answers:
            breathing.add(answers["breathing"])
        if "canWalk" in answers:
            can_walk.add(answers["canWalk"])
        if "signs" in answers:
            assert isinstance(answers["signs"], list)
            signs_counts.append(len(answers["signs"]))
            seen_tiles.update(answers["signs"])
    assert casualties == {"one", "two", "three_plus", "unsure"}
    assert awake == {"yes", "no", "unsure"}
    assert breathing == {"yes", "no", "unsure"}
    assert can_walk == {"yes", "no", "unsure"}
    assert seen_tiles == {f"T{i:02d}" for i in range(1, 12)}
    assert 0 in signs_counts
    assert max(signs_counts) == 11


def test_i18n_parity_script_and_translations_complete() -> None:
    en = _json(ROOT / "config" / "i18n" / "en.json")
    ta = _json(ROOT / "config" / "i18n" / "ta.json")
    en_keys = {key for key in en if not key.startswith("_")}
    ta_keys = {key for key in ta if not key.startswith("_")}
    m1_keys = {
        "app.demo_banner",
        "common.call_108",
        "common.call_112",
        "common.back",
        "common.not_sure",
        "common.yes",
        "common.no",
        "home.start",
        "home.stay_safe",
        "q1.title",
        "q2.title",
        "q3.title",
        "q4.title",
        "q4.none",
        "q5.title",
        "result.verification.designated_not_verified",
        "result.mock_alert",
        "result.call_108_now",
        "offcoverage.title",
    }
    assert m1_keys <= en_keys
    assert en_keys == ta_keys
    assert all(isinstance(ta[key], str) and ta[key].strip() for key in ta_keys)
    assert all(isinstance(en[key], str) and en[key].strip() for key in en_keys)
    assert all(ta[key] != en[key] for key in en_keys if key != "location.coords")
    assert any("\u0b80" <= ch <= "\u0bff" for ch in ta["q1.title"])
    assert "draft" in en["_status"].lower() and "draft" in en["_status"] or "DRAFT" in en["_status"]
    assert "வரைவு" in ta["_status"]

    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_i18n.py")],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"{len(en_keys)} content keys match" in result.stdout

    # The check script rejects missing and empty translations.
    spec = importlib.util.spec_from_file_location("check_i18n", ROOT / "scripts" / "check_i18n.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    tmp = Path(pytest.importorskip("tempfile").mkdtemp())
    en_tmp = tmp / "en.json"
    ta_tmp = tmp / "ta.json"
    en_tmp.write_text(json.dumps({"a": "Hello", "_status": "ok"}), encoding="utf-8")
    ta_tmp.write_text(json.dumps({"a": "", "_status": "ok", "extra": "x"}), encoding="utf-8")
    problems = module.check_i18n(en_tmp, ta_tmp)
    assert any("empty or non-string in ta: a" in p for p in problems)
    assert any("extra in ta" in p for p in problems)
    ta_tmp.write_text(json.dumps({"a": "வணக்கம்", "_status": "ok"}), encoding="utf-8")
    assert module.check_i18n(en_tmp, ta_tmp) == []
    en_tmp.write_text(json.dumps({"a": "Hello", "b": "Missing", "_status": "ok"}), encoding="utf-8")
    assert any("missing in ta: b" in p for p in module.check_i18n(en_tmp, ta_tmp))


def test_legal_data_quality_and_field_slots_remain_pending() -> None:
    legal = (ROOT / "docs" / "legal_checklist.md").read_text(encoding="utf-8")
    for gate in ("LR-02", "LR-03", "LR-04", "LR-05"):
        assert gate in legal
    assert legal.count("**PENDING**") >= 4
    for fragment in (
        "medical-device status",
        "disclaimers and data handling",
        "Section 134A",
        "PM RAHAT",
        "NK-48",
        "not legal advice",
        "UNASSIGNED",
    ):
        assert fragment.lower() in legal.lower()

    quality = (ROOT / "docs" / "data_quality_report.md").read_text(encoding="utf-8")
    for fragment in (
        "DRAFT",
        "120",
        "coords_checked=0",
        "phone_verified=0",
        "773",
        "29",
        "18",
        "135",
        "93,187.8",
        "1.7",
        "20.8",
        "113.0",
        "83/120",
        "black_spot",
        "1.0",
        "source_date",
        "Omandurar",
        "Royapettah",
        "paediatric",
    ):
        assert fragment in quality

    routing = _csv(ROOT / "tests" / "field" / "routing_check.csv")
    assert len(routing) == 10
    for row in routing:
        assert row["status"] == "NOT_RUN"
        assert row["checked_by"] == "" and row["checked_at"] == ""
        assert row["osrm_seconds"] == "" and row["map_seconds"] == ""
    assert not (ROOT / "tests" / "field" / "legs.csv").exists()
    speeds = (ROOT / "config" / "speeds.yaml").read_text(encoding="utf-8")
    assert "day: 1.0" in speeds and "night: 1.0" in speeds
    assert "PLACEHOLDER" in speeds or "assumptions" in speeds.lower()


def test_draft_gate_still_blocks_unverified_phase2_hospitals(tmp_path: Path) -> None:
    import sqlite3

    from pipeline._common import load_hospitals

    database = tmp_path / "phase2.db"
    conn = sqlite3.connect(database)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    try:
        sources = ingest.load_sources()
        hospitals = ingest.load_hospitals()
        designations = ingest.load_designations(
            hospital_ids={item["id"] for item in hospitals}
        )
        curated_id = next(item["id"] for item in sources if item["key"] == "curated_draft")
        with conn:
            ingest.upsert_sources(conn, sources)
            ingest.upsert_hospitals(conn, hospitals, curated_id)
            ingest.upsert_designations(conn, designations, curated_id)
            assert ingest.ensure_rule_set(conn) == "inserted"
        assert load_hospitals(conn, gated=True) == []
        assert len(load_hospitals(conn, gated=False)) == 120
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM hospital WHERE coords_checked=1 OR phone_verified=1"
        ).fetchone()
        assert row["n"] == 0
        # H004 has two separate scheme designations; no merged/duplicate row.
        rows = conn.execute(
            "SELECT scheme, level FROM designation WHERE hospital_id='H004' ORDER BY scheme"
        ).fetchall()
        assert [(r["scheme"], r["level"]) for r in rows] == [("NK48", 1), ("TAEI", 2)]
    finally:
        conn.close()
