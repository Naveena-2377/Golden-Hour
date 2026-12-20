"""Statewide road-time grid (WS6): synthetic OSRM fake, labelling, explicit routing failures.

The fake transport below is test-only.  Production code never uses it, and the real run uses
the local OSRM service.  Tests use pytest tmp_path for every database and output.
"""

from __future__ import annotations

import json
import sqlite3
import urllib.error
from pathlib import Path
from urllib.parse import parse_qs

import pytest

from pipeline._common import RoutingError, haversine_m
from pipeline.statewide_gap import (
    CLINICAL_STATUS,
    DEFAULT_SPACING_DEG,
    RULE_LABEL,
    build_grid,
    compute_statewide_grid,
    load_boundary_polygons,
    load_release_hospitals,
    point_in_rings,
    run_statewide_gap,
    summarise_statewide,
)

REAL_RELEASE = Path(__file__).resolve().parents[2] / "data/statewide/releases/statewide-001/tamil_nadu_hospitals.db"
SPEED_MPS = 15.0


def _parse_coords(path_part: str) -> list[tuple[float, float]]:
    out = []
    for item in path_part.split(";"):
        lon, lat = item.split(",")
        out.append((float(lon), float(lat)))
    return out


def make_fake_osrm(
    *,
    unreachable_destinations: set[tuple[float, float]] | None = None,
    far_sources: set[tuple[float, float]] | None = None,
    calls: list[str] | None = None,
):
    """Return a transport(url, timeout) -> OSRM-shaped table response.

    Durations are great-circle metres / 15 m/s.  Points in ``far_sources`` snap 3 km away
    (off network).  Destinations in ``unreachable_destinations`` come back as null.
    Both sets hold (lon, lat) tuples, the order OSRM uses.
    """
    unreachable = unreachable_destinations or set()
    far = far_sources or set()

    def transport(url: str, timeout: float) -> dict:
        if calls is not None:
            calls.append(url)
        base, _, query_text = url.partition("?")
        coords = _parse_coords(base.split("/table/v1/driving/")[1])
        query = parse_qs(query_text)
        src_idx = [int(x) for x in query["sources"][0].split(";")]
        dst_idx = [int(x) for x in query["destinations"][0].split(";")]
        durations, distances = [], []
        for i in src_idx:
            row_d, row_m = [], []
            for j in dst_idx:
                a, b = coords[i], coords[j]
                metres = haversine_m(a[0], a[1], b[0], b[1])
                if b in unreachable:
                    row_d.append(None)
                    row_m.append(None)
                else:
                    row_d.append(metres / SPEED_MPS)
                    row_m.append(metres)
            durations.append(row_d)
            distances.append(row_m)
        def wp(point_index: int) -> dict:
            lon, lat = coords[point_index]
            snap = 3000.0 if (lon, lat) in far else 10.0
            return {"location": [lon, lat], "distance": snap, "name": ""}
        return {
            "code": "Ok",
            "durations": durations,
            "distances": distances,
            "sources": [wp(i) for i in src_idx],
            "destinations": [wp(j) for j in dst_idx],
        }

    return transport


def _release_db(path: Path, *, synthetic: int = 0, hospitals: list[tuple] | None = None) -> Path:
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE v2_dataset_release (dataset_version TEXT, demo INTEGER, synthetic INTEGER,
            schema_version TEXT, generated_at TEXT, source_cutoff TEXT, state TEXT);
        CREATE TABLE v2_hospital (hospital_id TEXT, name_en TEXT, lat REAL, lon REAL,
            coordinates_verified INTEGER, ownership TEXT);
        """
    )
    conn.execute(
        "INSERT INTO v2_dataset_release VALUES ('test-001', 1, ?, '2.0.0', 'x', NULL, 'Tamil Nadu')",
        (synthetic,),
    )
    rows = hospitals if hospitals is not None else [
        ("H1", "Alpha", 13.0, 80.0, 0, "gov"),
        ("H2", "Beta", 11.0, 78.0, 0, "private"),
    ]
    conn.executemany("INSERT INTO v2_hospital VALUES (?, ?, ?, ?, ?, ?)", rows)
    conn.commit()
    conn.close()
    return path


HOSP_A = {"id": "H1", "name": "Alpha", "lat": 13.0, "lon": 80.0}
HOSP_B = {"id": "H2", "name": "Beta", "lat": 11.0, "lon": 78.0}


def test_grid_counts_and_ids_are_unique():
    cells = build_grid((8.0, 8.3, 77.0, 77.3), 0.1)
    assert len(cells) == 4 * 4
    assert len({c["id"] for c in cells}) == len(cells)


def test_default_spacing_is_about_11_km():
    cells = build_grid((8.0, 8.5, 77.0, 77.5), DEFAULT_SPACING_DEG)
    assert len(cells) == 36  # 6 x 6 inclusive centres


def test_point_in_rings_square():
    ring = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]  # (lon, lat)
    assert point_in_rings(0.5, 0.5, [ring])
    assert not point_in_rings(1.5, 0.5, [ring])


def test_boundary_loader_rejects_non_polygon(tmp_path):
    bad = tmp_path / "b.geojson"
    bad.write_text(json.dumps({"type": "Point", "coordinates": [0, 0]}), encoding="utf-8")
    with pytest.raises(RoutingError):
        load_boundary_polygons(bad)


def test_nearest_hospital_by_road_minutes():
    cells = [{"id": "p1", "lat": 12.9, "lon": 79.9}]  # close to Alpha
    results, excluded = compute_statewide_grid(
        cells, [HOSP_A, HOSP_B], osrm_url="http://fake", transport=make_fake_osrm()
    )
    assert excluded == 0
    row = results[0]
    assert row["status"] == "evaluated"
    assert row["hospital_id"] == "H1"
    expected_s = haversine_m(79.9, 12.9, 80.0, 13.0) / SPEED_MPS
    assert row["seconds"] == pytest.approx(expected_s, abs=0.1)
    assert row["minutes"] == round(expected_s / 60.0, 1)


def test_off_network_point_has_no_time_and_is_not_zero():
    cells = [{"id": "sea", "lat": 9.0, "lon": 80.3}]
    transport = make_fake_osrm(far_sources={(80.3, 9.0)})
    results, _ = compute_statewide_grid(cells, [HOSP_A], osrm_url="http://fake", transport=transport)
    assert results[0]["status"] == "off_network"
    assert results[0]["minutes"] is None


def test_all_unreachable_is_no_route_not_zero():
    cells = [{"id": "p1", "lat": 12.0, "lon": 79.0}]
    transport = make_fake_osrm(unreachable_destinations={(80.0, 13.0), (78.0, 11.0)})
    results, _ = compute_statewide_grid(cells, [HOSP_A, HOSP_B], osrm_url="http://fake", transport=transport)
    assert results[0]["status"] == "no_route"
    assert results[0]["minutes"] is None


def test_unreachable_destination_is_skipped_not_zeroed():
    cells = [{"id": "p1", "lat": 12.9, "lon": 79.9}]
    transport = make_fake_osrm(unreachable_destinations={(80.0, 13.0)})
    results, _ = compute_statewide_grid(cells, [HOSP_A, HOSP_B], osrm_url="http://fake", transport=transport)
    assert results[0]["hospital_id"] == "H2"
    assert results[0]["minutes"] > 0


def test_osrm_connection_failure_raises_explicit_error_never_straight_line():
    def down(url: str, timeout: float) -> dict:
        raise urllib.error.URLError("connection refused")

    with pytest.raises(RoutingError):
        compute_statewide_grid([{"id": "p", "lat": 12.0, "lon": 79.0}], [HOSP_A],
                               osrm_url="http://fake", transport=down)


def test_osrm_non_ok_code_raises_routing_error():
    def bad(url: str, timeout: float) -> dict:
        return {"code": "NoTable", "message": "nope"}

    with pytest.raises(RoutingError):
        compute_statewide_grid([{"id": "p", "lat": 12.0, "lon": 79.0}], [HOSP_A],
                               osrm_url="http://fake", transport=bad)


def test_run_writes_nothing_when_osrm_unreachable(tmp_path):
    db = _release_db(tmp_path / "release.db")

    def down(url: str, timeout: float) -> dict:
        raise urllib.error.URLError("refused")

    out = tmp_path / "out"
    with pytest.raises(RoutingError):
        run_statewide_gap(db, out, osrm_url="http://fake", spacing_deg=2.0, transport=down)
    assert not (out / "statewide_gaps.geojson").exists()
    assert not (out / "summary.json").exists()


def test_synthetic_release_is_refused(tmp_path):
    db = _release_db(tmp_path / "release.db", synthetic=1)
    with pytest.raises(RoutingError):
        run_statewide_gap(db, tmp_path / "out", osrm_url="http://fake", transport=make_fake_osrm())


def test_output_is_labelled_mock_rule_not_clinical(tmp_path):
    db = _release_db(tmp_path / "release.db")
    out = tmp_path / "out"
    result = run_statewide_gap(db, out, osrm_url="http://fake", spacing_deg=1.0,
                               transport=make_fake_osrm())
    data = json.loads((out / "statewide_gaps.geojson").read_text(encoding="utf-8"))
    assert data["label"] == RULE_LABEL == "MOCK RULE, NOT CLINICAL"
    assert data["meta"]["clinical_status"] == CLINICAL_STATUS == "not_approved"
    assert data["meta"]["demo_release"] is True
    assert data["meta"]["routing"]["estimate"] is True
    assert all(f["properties"]["rule_label"] == RULE_LABEL for f in data["features"])
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["label"] == RULE_LABEL
    assert summary["summary"] == result["summary"]


def test_summary_thresholds_are_strictly_over():
    results = [
        {"status": "evaluated", "minutes": m, "lat": 12.0}
        for m in (5.0, 10.0, 15.0, 25.0, 35.0)
    ] + [{"status": "no_route", "minutes": None, "lat": 12.0}]
    summary = summarise_statewide(results, 0.1)
    assert summary["evaluated_points"] == 5
    assert summary["no_route_points"] == 1
    assert summary["median_min"] == 15.0
    assert summary["worst_min"] == 35.0
    assert summary["share_over_10_min"] == 0.6  # 15, 25, 35 (10.0 is not over 10)
    assert summary["area_km2_over_30_min"] > 0
    assert summary["area_km2_over_10_min"] > summary["area_km2_over_30_min"]


def test_summary_with_no_evaluated_points_is_null_not_zero():
    summary = summarise_statewide([{"status": "off_network", "minutes": None, "lat": 9.0}], 0.1)
    assert summary["median_min"] is None
    assert summary["worst_min"] is None
    assert summary["share_over_10_min"] is None


def test_requests_respect_location_limit(tmp_path):
    calls: list[str] = []
    cells = build_grid((12.0, 13.0, 79.0, 80.0), 0.05)  # > 50 sources
    hospitals = [
        {"id": f"H{i}", "name": f"h{i}", "lat": 12.0 + i * 0.01, "lon": 79.5} for i in range(120)
    ]
    compute_statewide_grid(cells, hospitals, osrm_url="http://fake",
                           transport=make_fake_osrm(calls=calls))
    assert len(calls) > 1
    for url in calls:
        coord_part = url.partition("?")[0].split("/table/v1/driving/")[1]
        assert len(coord_part.split(";")) <= 100


def test_real_release_loads_with_coordinates_unverified():
    if not REAL_RELEASE.is_file():
        pytest.skip("local statewide release not present")
    hospitals, release = load_release_hospitals(REAL_RELEASE)
    assert len(hospitals) == 743
    assert release["synthetic"] is False
    assert release["coordinates_verified"] == 0
    assert release["coordinates_unverified"] == 743
