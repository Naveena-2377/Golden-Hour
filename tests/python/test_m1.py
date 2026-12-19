"""M1 ingest and corridor contract tests (isolated temporary databases)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from pipeline import corridor, ingest
from pipeline._common import ROOT, DataError, load_hospitals

SCHEMA = ROOT / "db" / "schema.sql"


def _temp_db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    return conn


def test_curated_m1_files_match_contract_and_stay_draft() -> None:
    sources = ingest.load_sources()
    assert len(sources) == 13
    assert len({item["id"] for item in sources}) == 13
    source_by_key = {item["key"]: item for item in sources}
    assert source_by_key["curated_draft"]["retrieved_on"] == "2026-12-18"
    for key in ("go46_2022", "fsr_nh4_2011", "eoi_ro_chennai_2018", "nk48_directory_api"):
        assert source_by_key[key]["retrieved_on"] == "2026-12-19"
    assert all(item["retrieved_on"] in {"2026-12-18", "2026-12-19"} for item in sources)

    hospitals = ingest.load_hospitals()
    assert len(hospitals) == 120
    assert [item["id"] for item in hospitals] == [f"H{i:03d}" for i in range(1, 121)]
    for hospital in hospitals:
        assert hospital["coords_checked"] == 0
        assert hospital["phone_verified"] == 0
        assert hospital["phone"] is None
        assert hospital["ownership"] in {"gov", "private"}
        assert hospital["lat"] < 14 and hospital["lon"] < 81
        if int(hospital["id"][1:]) <= 15:
            assert hospital["ownership"] == "gov"
            assert hospital["source_date"] == "2026-12-18"
        else:
            assert hospital["source_date"] == "2026-12-19"
            assert hospital["is_emergency"] == 0

    designations = ingest.load_designations(
        hospital_ids={item["id"] for item in hospitals}
    )
    assert len(designations) == 135
    assert {item["level"] for item in designations} == {1, 2, 3}
    assert {item["scheme"] for item in designations} == {"TAEI", "NK48"}
    taei = [item for item in designations if item["scheme"] == "TAEI"]
    nk48 = [item for item in designations if item["scheme"] == "NK48"]
    assert len(taei) == 15
    assert len(nk48) == 120
    assert {item["hospital_id"] for item in taei} == {
        f"H{i:03d}" for i in range(1, 16)
    }
    assert {item["hospital_id"] for item in nk48} == {
        item["id"] for item in hospitals
    }

    manifest = json.loads(
        (ROOT / "data" / "raw" / "manifest.json").read_text(encoding="utf-8")
    )
    assert len(manifest["documents"]) == 12
    doc_by_key = {document["key"]: document for document in manifest["documents"]}
    for key in ("go46_2022", "fsr_nh4_2011", "eoi_ro_chennai_2018", "nk48_directory_api"):
        document = doc_by_key[key]
        assert isinstance(document["source_url"], str) and document["source_url"].startswith("https://")
        assert document["retrieved_on"] == "2026-12-19"
        raw = ROOT / document["raw_path"]
        assert raw.exists()
        assert raw.stat().st_size == document["bytes"]
        assert hashlib.sha256(raw.read_bytes()).hexdigest() == document["sha256"]
    for document in manifest["documents"]:
        raw = ROOT / document["raw_path"]
        assert raw.exists()
        assert hashlib.sha256(raw.read_bytes()).hexdigest() == document["sha256"]
        if document["key"] in {"go46_2022", "fsr_nh4_2011", "eoi_ro_chennai_2018", "nk48_directory_api"}:
            assert document["retrieved_on"] == "2026-12-19"
        else:
            assert document["retrieved_on"] == "2026-12-18"
    assert "date_semantics" in manifest and "phase2_retrieval_date" in manifest


def test_ingest_is_idempotent_and_preserves_human_checks(tmp_path: Path) -> None:
    database = tmp_path / "ingest.db"
    conn = _temp_db(database)
    try:
        sources = ingest.load_sources()
        hospitals = ingest.load_hospitals()
        designations = ingest.load_designations(
            hospital_ids={item["id"] for item in hospitals}
        )
        curated_id = next(
            item["id"] for item in sources if item["key"] == "curated_draft"
        )
        with conn:
            ingest.upsert_sources(conn, sources)
            ingest.upsert_hospitals(conn, hospitals, curated_id)
            ingest.upsert_designations(conn, designations, curated_id)
            assert ingest.ensure_rule_set(conn) == "inserted"
            assert ingest.ensure_rule_set(conn) == "updated"
        # Every draft row is unchecked and therefore excluded from the pack gate.
        assert load_hospitals(conn, gated=True) == []
        assert len(load_hospitals(conn, gated=False)) == 120
        queue = ingest.review_queue(conn)
        assert len(queue) == 120
        assert all("coords_unchecked" in item["reasons"] for item in queue)

        # Simulate an out-of-band human map/phone check, then re-ingest.
        with conn:
            conn.execute(
                """
                UPDATE hospital
                SET coords_checked = 1, phone = '+910000000001', phone_verified = 1
                WHERE id = 'H001'
                """
            )
            ingest.upsert_sources(conn, sources)
            ingest.upsert_hospitals(conn, hospitals, curated_id)
            ingest.upsert_designations(conn, designations, curated_id)
        row = conn.execute(
            "SELECT coords_checked, phone, phone_verified FROM hospital WHERE id='H001'"
        ).fetchone()
        assert dict(row) == {
            "coords_checked": 1,
            "phone": "+910000000001",
            "phone_verified": 1,
        }
        assert [item["id"] for item in load_hospitals(conn, gated=True)] == ["H001"]
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM hospital WHERE coords_checked = 1"
            ).fetchone()[0]
            == 1
        )

        # Approved rule sets are never overwritten by ingest.
        with conn:
            conn.execute(
                "UPDATE rule_set SET status='approved', approved_by='reviewer', "
                "approved_on='2026-12-19' WHERE version='0.1-demo'"
            )
        assert ingest.ensure_rule_set(conn) == "preserved"
        assert (
            conn.execute(
                "SELECT status FROM rule_set WHERE version='0.1-demo'"
            ).fetchone()[0]
            == "approved"
        )
    finally:
        conn.close()


def test_match_hospitals_and_review_queue_flag_possible_duplicates(
    tmp_path: Path,
) -> None:
    conn = _temp_db(tmp_path / "match.db")
    try:
        with conn:
            conn.execute(
                "INSERT INTO source (id, name, url, retrieved_on) "
                "VALUES (1, 'fixture', NULL, '2026-12-18')"
            )
            conn.executemany(
                """
                INSERT INTO hospital (
                    id, name_en, lat, lon, ownership, phone_verified,
                    is_emergency, coords_checked, source_id, updated_on
                ) VALUES (?, ?, ?, ?, 'gov', 0, 1, 0, 1, '2026-12-18')
                """,
                [
                    ("H001", "Government Hospital Example", 12.9, 79.8),
                    ("H002", "Govt Hospital Example", 12.9005, 79.8005),
                    ("H003", "Unrelated Facility", 13.5, 80.2),
                ],
            )
        matches = ingest.match_hospitals(conn, max_distance_m=2000, min_name_similarity=0.7)
        assert len(matches) == 1
        assert {matches[0]["a_id"], matches[0]["b_id"]} == {"H001", "H002"}
        assert matches[0]["distance_m"] < 100
        queue = ingest.review_queue(conn, max_distance_m=2000, min_name_similarity=0.7)
        by_id = {item["hospital_id"]: item for item in queue}
        assert set(by_id) == {"H001", "H002", "H003"}
        assert "possible_duplicate" in by_id["H001"]["reasons"]
        assert "possible_duplicate" in by_id["H002"]["reasons"]
        assert "possible_duplicate" not in by_id["H003"]["reasons"]
        assert by_id["H003"]["possible_matches"] == []
        assert by_id["H001"]["possible_matches"][0]["other_id"] == "H002"
    finally:
        conn.close()


def test_ingest_validation_rejects_bad_rows(tmp_path: Path) -> None:
    header = ",".join(ingest.HOSPITAL_COLUMNS)
    bad = tmp_path / "bad.csv"
    bad.write_text(
        header
        + "\nH001,Facility,,13.0,80.0,,gov,,0,1,0,source,2026-12-18\n"
        + "H002,Facility,,13.0,80.0,,gov,+91123,0,1,0,source,2026-12-18\n",
        encoding="utf-8",
    )
    with pytest.raises(DataError, match="unverified phone"):
        ingest.load_hospitals(bad)
    wrong_header = tmp_path / "wrong.csv"
    wrong_header.write_text("id,name_en\nH001,Facility\n", encoding="utf-8")
    with pytest.raises(DataError, match="columns must be exactly"):
        ingest.load_hospitals(wrong_header)


def test_corridor_demand_points_are_directional_and_idempotent(tmp_path: Path) -> None:
    definition = corridor.load_corridor_definition()
    assert definition["id"] == "corridor-x"
    assert definition["km_min"] == pytest.approx(13.8)
    assert definition["km_max"] == pytest.approx(107.091)
    geometry_path = corridor.resolve_geometry_path(definition)
    geojson_text = geometry_path.read_text(encoding="utf-8")
    coords = corridor.normalise_geojson_linestring(geojson_text)
    points = corridor.build_demand_points(definition, coords)

    assert len(points) == 94 * 2
    assert points[0]["id"] == "P0140F" and points[-1]["id"] == "P1070R"
    assert {point["km"] for point in points} == set(range(14, 108))
    assert {point["direction"] for point in points} == {"F", "R"}
    assert all(point["black_spot"] is None for point in points)
    for km in range(14, 108):
        forward = next(
            point for point in points
            if point["km"] == km and point["direction"] == "F"
        )
        reverse = next(
            point for point in points
            if point["km"] == km and point["direction"] == "R"
        )
        assert forward["id"] == f"P{km * 10:04d}F"
        assert reverse["id"] == f"P{km * 10:04d}R"
        assert (forward["lat"], forward["lon"]) == (reverse["lat"], reverse["lon"])

    # Geometry is oriented from Maduravoyal (km_min) toward Walajapet (km_max).
    assert points[0]["lon"] > points[-2]["lon"]
    # Consecutive integer chainage points use linear chainage mapping on the
    # calibrated draft geometry; they are not OSRM distance and spacing is ~0.999 km.
    _utm, cumulative = corridor._utm_lengths(coords)
    expected_spacing = cumulative[-1] / (definition["km_max"] - definition["km_min"])
    assert expected_spacing == pytest.approx(998.9, abs=1.0)

    with pytest.raises(DataError):
        corridor.split_line_utm(coords, 13.8, 107.091, interval_km=2.0)

    database = tmp_path / "corridor.db"
    conn = _temp_db(database)
    try:
        with conn:
            corridor.upsert_corridor(conn, definition, geojson_text)
            first = corridor.upsert_demand_points(conn, "corridor-x", points)
            second = corridor.upsert_demand_points(conn, "corridor-x", points)
        assert first == second == 188
        assert conn.execute("SELECT COUNT(*) FROM demand_point").fetchone()[0] == 188
        row = conn.execute(
            "SELECT km_min, km_max, dir_label_f_en, dir_label_r_en FROM corridor"
        ).fetchone()
        assert row["km_min"] == pytest.approx(13.8)
        assert row["km_max"] == pytest.approx(107.091)
        assert row["dir_label_f_en"].startswith("Towards Walajapet")
        assert row["dir_label_r_en"].startswith("Towards Maduravoyal")
    finally:
        conn.close()


def test_black_spots_are_optional_and_snap_only_when_supplied() -> None:
    assert corridor.load_black_spots() == []
    points = [
        {"id": "P0140F", "lat": 13.0, "lon": 80.0},
        {"id": "P0140R", "lat": 13.0, "lon": 80.0},
        {"id": "P0150F", "lat": 13.02, "lon": 80.0},
    ]
    assert corridor.snap_black_spots(points, [], max_m=500.0) == {}
    spots = [{"lat": 13.0002, "lon": 80.0, "label": "Official spot A"}]
    assert corridor.snap_black_spots(points, spots, max_m=500.0) == {
        "P0140F": "Official spot A",
        "P0140R": "Official spot A",
    }
    with pytest.raises(DataError):
        corridor.snap_black_spots(points, spots, max_m=0)
