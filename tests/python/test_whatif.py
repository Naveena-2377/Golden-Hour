"""Isolated tests for what-if simulation (M2-07 / Task 12)."""

from __future__ import annotations

import copy
import json
import sqlite3
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

from pipeline._common import WhatIfError
from pipeline.gap import compute_gaps
from pipeline.whatif import apply, diff, run_whatif
from tests.python._db_helpers import build_sample_db

RUN_ID = "2026-12-16T09-30Z-sample"


def _request(**overrides: Any) -> dict[str, Any]:
    request: dict[str, Any] = {
        "corridor": "corridor-x",
        "category": "red",
        "period": "day",
        "changes": [],
    }
    request.update(overrides)
    return request


def _feature(point_id: str, gap: float | None) -> dict[str, Any]:
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [[80.0, 12.0], [80.1, 12.1]]},
        "properties": {"point_id": point_id, "gap_min": gap},
    }


def _collection(
    *gaps: tuple[float | None, float | None],
    median: float | None,
    worst: float | None,
) -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "summary": {"median_gap_min": median, "worst_gap_min": worst},
        "features": [
            _feature(f"P{index:04d}F", gap) for index, (gap, _length) in enumerate(gaps)
        ],
    }


def _hospital_snapshot(conn: sqlite3.Connection) -> list[tuple[Any, ...]]:
    return [
        tuple(row)
        for row in conn.execute(
            "SELECT id, level FROM hospital h LEFT JOIN designation d "
            "ON d.hospital_id = h.id ORDER BY h.id, d.scheme"
        ).fetchall()
    ]


def _table_snapshot(conn: sqlite3.Connection, table: str) -> list[tuple[Any, ...]]:
    return [
        tuple(row)
        for row in conn.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall()
    ]


# ---------------------------------------------------------------------------
# apply()


def test_apply_creates_isolated_scenario_and_combines_changes():
    hospitals = {
        "H1": {
            "id": "H1",
            "level": 2,
            "is_emergency": False,
            "ownership": "gov",
            "nested": {"keep": [1, 2]},
        },
        "H2": {"id": "H2", "level": 3, "is_emergency": True},
    }
    original = copy.deepcopy(hospitals)
    scenario = apply(
        [
            {"hospital_id": "H1", "set_level": 1},
            {"hospital_id": "H1", "restore_capability": "ct"},
            {"hospital_id": "H1", "restore_capability": "emergency"},
            {"hospital_id": "H1", "restore_capability": "ct"},  # exact duplicate
            {"hospital_id": "H2", "set_level": 2},
            {"hospital_id": "H1", "set_level": 1},  # repeat is idempotent
        ],
        hospitals,
    )
    assert hospitals == original
    assert scenario["H1"]["level"] == 1
    assert scenario["H1"]["restored_capabilities"] == ("ct", "emergency")
    assert scenario["H1"]["is_emergency"] is False  # baseline flag not mutated
    assert scenario["H1"]["nested"] == {"keep": [1, 2]}
    assert scenario["H2"]["level"] == 2
    assert "restored_capabilities" not in scenario["H2"]
    # Deep copy: mutating scenario does not touch input.
    scenario["H1"]["nested"]["keep"].append(3)
    assert hospitals["H1"]["nested"]["keep"] == [1, 2]


def test_apply_accepts_sequence_of_hospitals_and_copies_without_changes():
    rows = [{"id": "H1", "level": 2}, {"id": "H2", "level": 3}]
    scenario = apply([], rows)
    assert set(scenario) == {"H1", "H2"}
    assert scenario["H1"] == rows[0] and scenario["H1"] is not rows[0]
    assert apply([], {}) == {}


@pytest.mark.parametrize(
    ("changes", "match"),
    [
        ([{"hospital_id": "H999", "set_level": 1}], "unknown hospital"),
        ([{"hospital_id": "H1", "set_level": 0}], "set_level"),
        ([{"hospital_id": "H1", "set_level": 4}], "set_level"),
        ([{"hospital_id": "H1", "set_level": "1"}], "set_level"),
        ([{"hospital_id": "H1", "set_level": True}], "set_level"),
        ([{"hospital_id": "H1", "set_level": None}], "set_level"),
        ([{"hospital_id": "H1", "restore_capability": "MRI"}], "restore_capability"),
        ([{"hospital_id": "H1", "restore_capability": None}], "restore_capability"),
        ([{"hospital_id": "", "set_level": 1}], "hospital_id"),
        ([{"hospital_id": 12, "set_level": 1}], "hospital_id"),
        ([{"hospital_id": "H1"}], "must specify"),
        ([{"hospital_id": "H1", "set_level": 2, "extra": 1}], "unknown field"),
        (["not-a-mapping"], "must be an object"),
        ("not-a-list", "changes must be a list"),
        ([{"hospital_id": "H1", "set_level": 1},
          {"hospital_id": "H1", "set_level": 2}], "contradictory"),
    ],
)
def test_apply_rejects_invalid_changes(changes, match):
    hospitals = {"H1": {"id": "H1", "level": 2}}
    with pytest.raises(WhatIfError, match=match):
        apply(changes, hospitals)


def test_apply_rejects_bad_hospital_snapshots():
    with pytest.raises(WhatIfError, match="mapping or sequence"):
        apply([], 12)  # type: ignore[arg-type]
    with pytest.raises(WhatIfError, match="must be an object"):
        apply([], {"H1": "bad"})  # type: ignore[dict-item]
    with pytest.raises(WhatIfError, match="does not match"):
        apply([], {"H1": {"id": "H2", "level": 1}})
    with pytest.raises(WhatIfError, match="duplicate"):
        apply([], [{"id": "H1"}, {"id": "H1"}])


# ---------------------------------------------------------------------------
# diff()


def test_diff_counts_improvements_savings_and_ignores_unknown_pairs():
    base = _collection((20.0, None), (10.0, None), (5.0, None), (None, None),
                       median=10.0, worst=20.0)
    scenario = _collection((12.0, None), (15.0, None), (5.0, None), (8.0, None),
                           median=10.0, worst=15.0)
    delta = diff(base, scenario)
    # Point 0 improved by 8; point 1 worsened by -5; point 2 unchanged;
    # point 3 unknown baseline -> not counted as improvement/saving.
    assert delta == {
        "km_improved": 1.0,
        "median_gap_delta_min": 0.0,
        "worst_gap_delta_min": -5.0,
        "total_minutes_saved": 3.0,
    }


def test_diff_weights_partial_segments_and_reports_worsening():
    base = _collection((20.0, None), (10.0, None), median=15.0, worst=20.0)
    scenario = _collection((8.0, None), (18.0, None), median=13.0, worst=18.0)
    delta = diff(base, scenario, lengths={"P0000F": 0.5, "P0001F": 0.25})
    assert delta["km_improved"] == pytest.approx(0.5)
    assert delta["total_minutes_saved"] == pytest.approx((12.0 * 0.5) + (-8.0 * 0.25))
    assert delta["median_gap_delta_min"] == pytest.approx(-2.0)
    assert delta["worst_gap_delta_min"] == pytest.approx(-2.0)


def test_diff_no_improvement_and_missing_summary_values_are_null():
    base = _collection((None, None), median=None, worst=None)
    scenario = _collection((5.0, None), median=5.0, worst=5.0)
    delta = diff(base, scenario)
    assert delta == {
        "km_improved": 0.0,
        "median_gap_delta_min": None,
        "worst_gap_delta_min": None,
        "total_minutes_saved": 0.0,
    }
    # Known baseline -> scenario becomes unknown: no invented numeric delta.
    reverse = diff(scenario, base)
    assert reverse == delta


def test_diff_identical_collections_are_all_zero():
    collection = _collection((1.5, None), (2.5, None), median=2.0, worst=2.5)
    assert diff(collection, collection) == {
        "km_improved": 0.0,
        "median_gap_delta_min": 0.0,
        "worst_gap_delta_min": 0.0,
        "total_minutes_saved": 0.0,
    }


def test_diff_rounding_is_stable_on_repeating_values():
    base = _collection((1 / 3, None), median=1 / 3, worst=1 / 3)
    scenario = _collection((1 / 7, None), median=1 / 7, worst=1 / 7)
    delta = diff(base, scenario)
    assert delta["km_improved"] == 1.0
    assert delta["median_gap_delta_min"] == pytest.approx(1 / 7 - 1 / 3, abs=1e-6)
    assert delta["worst_gap_delta_min"] == pytest.approx(1 / 7 - 1 / 3, abs=1e-6)
    assert delta["total_minutes_saved"] == pytest.approx(1 / 3 - 1 / 7, abs=1e-6)


@pytest.mark.parametrize(
    ("base", "scenario", "match"),
    [
        ("bad", {"summary": {}, "features": []}, "base must be"),
        ({"summary": {}, "features": []}, {"features": []}, "missing a summary"),
        (
            {"summary": {"median_gap_min": 1, "worst_gap_min": 1}},
            {"summary": {"median_gap_min": 1, "worst_gap_min": 1}},
            "features list",
        ),
        (
            {"summary": {"median_gap_min": 1, "worst_gap_min": 1},
             "features": [_feature("P0001F", 1)]},
            {"summary": {"median_gap_min": 1, "worst_gap_min": 1},
             "features": [_feature("P0002F", 1)]},
            "same points",
        ),
        (
            {"summary": {"median_gap_min": 1, "worst_gap_min": 1},
             "features": [_feature("P0001F", -1)]},
            {"summary": {"median_gap_min": 1, "worst_gap_min": 1},
             "features": [_feature("P0001F", 1)]},
            "invalid gap_min",
        ),
        (
            {"summary": {"median_gap_min": "1", "worst_gap_min": 1},
             "features": []},
            {"summary": {"median_gap_min": 1, "worst_gap_min": 1},
             "features": []},
            "must be finite",
        ),
    ],
)
def test_diff_rejects_malformed_collections(base, scenario, match):
    with pytest.raises(WhatIfError, match=match):
        diff(base, scenario)


def test_diff_rejects_invalid_segment_lengths():
    collection = _collection((1.0, None), median=1.0, worst=1.0)
    for lengths in (
        {"P0000F": 0},
        {"P0000F": float("nan")},
        {"P0000F": "1"},
        {},
        "bad",
    ):
        with pytest.raises(WhatIfError):
            diff(collection, collection, lengths=lengths)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# run_whatif()


def test_set_level_scenario_matches_hand_calculated_contract(tmp_path):
    conn = build_sample_db(tmp_path / "whatif.db")
    before = _table_snapshot(conn, "gap_result")
    response = run_whatif(
        _request(changes=[{"hospital_id": "H004", "set_level": 1}]),
        conn=conn,
        pack_version="2026.12.1",
    )
    assert set(response) == {"base", "scenario", "delta", "geojson"}
    assert response["base"] == {
        "corridor": "corridor-x",
        "category": "red",
        "period": "day",
        "total_km": 2.0,
        "km_with_gap": 2.0,
        "median_gap_min": 26.0,
        "worst_gap_min": 35.0,
        "km_over_10": 2.0,
        "km_over_20": 1.0,
        "km_over_30": 1.0,
    }
    # H004 becomes scenario L1: P0420F gap 15-5=10; P0800F gap 12-10=2.
    assert response["scenario"]["median_gap_min"] == 6.0
    assert response["scenario"]["worst_gap_min"] == 10.0
    assert response["scenario"]["km_with_gap"] == 2.0
    assert response["delta"] == {
        "km_improved": 2.0,
        "median_gap_delta_min": -20.0,
        "worst_gap_delta_min": -25.0,
        "total_minutes_saved": 40.0,
    }
    assert response["geojson"] is None
    # No gap_result, hospital/designation or run mutation.
    assert _table_snapshot(conn, "gap_result") == before
    assert _hospital_snapshot(conn) == [
        ("H001", 1), ("H002", 3), ("H003", 2), ("H004", 2),
    ]
    assert conn.execute("SELECT COUNT(*) FROM run").fetchone()[0] == 1
    conn.close()


def test_empty_changes_is_stable_noop(tmp_path):
    conn = build_sample_db(tmp_path / "whatif.db")
    response = run_whatif(_request(), conn=conn, pack_version="2026.12.1")
    assert response["base"] == response["scenario"]
    assert response["delta"] == {
        "km_improved": 0.0,
        "median_gap_delta_min": 0.0,
        "worst_gap_delta_min": 0.0,
        "total_minutes_saved": 0.0,
    }
    assert response["geojson"] is None
    conn.close()


def test_include_geojson_returns_scenario_collection_without_writing_files(
    tmp_path, monkeypatch
):
    db_path = tmp_path / "whatif.db"
    conn = build_sample_db(db_path)
    monkeypatch.setattr(
        "pipeline.gap._write_json_atomic",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("file write")),
    )
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("network")),
    )
    response = run_whatif(
        _request(
            changes=[{"hospital_id": "H004", "set_level": 1}],
            include_geojson=True,
        ),
        conn=conn,
        pack_version="2026.12.1",
    )
    geojson = response["geojson"]
    assert geojson["type"] == "FeatureCollection"
    assert geojson["summary"] == response["scenario"]
    assert geojson["meta"]["run_id"] == RUN_ID
    assert geojson["meta"]["pack_version"] == "2026.12.1"
    props = {f["properties"]["point_id"]: f["properties"] for f in geojson["features"]}
    assert props["P0420F"]["suitable_id"] == "H004"
    assert props["P0420F"]["gap_min"] == 10.0
    assert props["P0800F"]["gap_min"] == 2.0
    conn.close()


def test_scenario_worsening_yellow_gap_reports_positive_deltas(tmp_path):
    conn = build_sample_db(tmp_path / "whatif.db")
    response = run_whatif(
        _request(
            category="yellow",
            changes=[{"hospital_id": "H002", "set_level": 1}],
        ),
        conn=conn,
        pack_version="2026.12.1",
    )
    # H002 leaves the preferred gov L2/L3 group; H004 becomes suitable.
    assert response["base"]["median_gap_min"] == 1.5
    assert response["base"]["worst_gap_min"] == 3.0
    assert response["scenario"]["median_gap_min"] == 6.0
    assert response["scenario"]["worst_gap_min"] == 10.0
    assert response["delta"] == {
        "km_improved": 0.0,
        "median_gap_delta_min": 4.5,
        "worst_gap_delta_min": 7.0,
        "total_minutes_saved": -9.0,
    }
    conn.close()


def test_restore_emergency_capability_changes_scenario_only(tmp_path):
    conn = build_sample_db(tmp_path / "whatif.db")
    # H002 loses its baseline emergency capability; H004 is the remaining
    # preferred gov L2/3 destination.
    conn.execute("UPDATE hospital SET is_emergency = 0 WHERE id = 'H002'")
    conn.commit()
    before = _hospital_snapshot(conn)
    baseline = run_whatif(
        _request(category="yellow"), conn=conn, pack_version="2026.12.1"
    )
    assert baseline["base"]["median_gap_min"] == 5.0
    assert baseline["base"]["worst_gap_min"] == 10.0
    response = run_whatif(
        _request(
            category="yellow",
            changes=[{"hospital_id": "H002", "restore_capability": "emergency"}],
        ),
        conn=conn,
        pack_version="2026.12.1",
    )
    assert response["scenario"]["median_gap_min"] == 1.5
    assert response["scenario"]["worst_gap_min"] == 3.0
    assert response["delta"] == {
        "km_improved": 1.0,
        "median_gap_delta_min": -3.5,
        "worst_gap_delta_min": -7.0,
        "total_minutes_saved": 7.0,
    }
    # DB flag remains unchanged after simulation.
    assert _hospital_snapshot(conn) == before
    conn.close()


def test_restore_emergency_makes_red_destination_calculable(tmp_path):
    conn = build_sample_db(tmp_path / "whatif.db")
    # Without emergency capability H001 is not a valid Red L1 destination.
    conn.execute("UPDATE hospital SET is_emergency = 0 WHERE id = 'H001'")
    conn.commit()
    baseline = run_whatif(_request(), conn=conn, pack_version="2026.12.1")
    assert baseline["base"]["median_gap_min"] is None
    assert baseline["base"]["worst_gap_min"] is None
    response = run_whatif(
        _request(
            changes=[{"hospital_id": "H001", "restore_capability": "emergency"}]
        ),
        conn=conn,
        pack_version="2026.12.1",
    )
    assert response["scenario"]["median_gap_min"] == 26.0
    assert response["scenario"]["worst_gap_min"] == 35.0
    assert response["delta"] == {
        "km_improved": 0.0,
        "median_gap_delta_min": None,
        "worst_gap_delta_min": None,
        "total_minutes_saved": 0.0,
    }
    conn.close()


def test_restore_non_emergency_capability_uses_rule_requirements(tmp_path):
    db_path = tmp_path / "whatif-cap.db"
    conn = build_sample_db(db_path)
    rules = {
        "version": "0.1-demo",
        "status": "draft",
        "thresholds": {"red_l1_max_km": 20},
        "destination": {
            "yellow": {"prefer": {"ownership": "gov", "levels": [2, 3]}},
        },
        "required_capabilities": {"yellow": ["emergency", "ct"]},
    }
    conn.execute(
        "UPDATE rule_set SET body = ? WHERE version = '0.1-demo'",
        (json.dumps(rules),),
    )
    conn.commit()
    # H002 (L3 gov) is not assumed to have CT under the baseline capability model.
    baseline = run_whatif(
        _request(category="yellow"),
        conn=conn,
        pack_version="2026.12.1",
    )
    assert baseline["base"]["median_gap_min"] is None
    assert baseline["base"]["worst_gap_min"] is None
    assert baseline["base"]["km_with_gap"] == 0.0
    scenario = run_whatif(
        _request(
            category="yellow",
            changes=[{"hospital_id": "H002", "restore_capability": "ct"}],
        ),
        conn=conn,
        pack_version="2026.12.1",
    )
    assert scenario["scenario"]["median_gap_min"] == 1.5
    assert scenario["scenario"]["worst_gap_min"] == 3.0
    # Previously unknown gap becomes calculable but no numeric delta is invented.
    assert scenario["delta"] == {
        "km_improved": 0.0,
        "median_gap_delta_min": None,
        "worst_gap_delta_min": None,
        "total_minutes_saved": 0.0,
    }
    conn.close()


def test_previously_calculable_gap_becomes_unknown(tmp_path):
    conn = build_sample_db(tmp_path / "whatif.db")
    response = run_whatif(
        _request(changes=[{"hospital_id": "H001", "set_level": 2}]),
        conn=conn,
        pack_version="2026.12.1",
    )
    assert response["base"]["median_gap_min"] == 26.0
    assert response["scenario"]["median_gap_min"] is None
    assert response["scenario"]["worst_gap_min"] is None
    assert response["scenario"]["total_km"] == 2.0
    assert response["scenario"]["km_with_gap"] == 0.0
    assert response["delta"] == {
        "km_improved": 0.0,
        "median_gap_delta_min": None,
        "worst_gap_delta_min": None,
        "total_minutes_saved": 0.0,
    }
    conn.close()


def test_multiple_changes_affect_same_locations_consistently(tmp_path):
    conn = build_sample_db(tmp_path / "whatif.db")
    response = run_whatif(
        _request(
            changes=[
                {"hospital_id": "H002", "set_level": 1},
                {"hospital_id": "H004", "set_level": 1},
            ]
        ),
        conn=conn,
        pack_version="2026.12.1",
    )
    # P0420F suitable becomes H002 (480s) vs emergency H003 (300s): gap 3m.
    # P0800F emergency/suitable both H002 (600s): gap 0m.
    assert response["scenario"]["median_gap_min"] == 1.5
    assert response["scenario"]["worst_gap_min"] == 3.0
    assert response["scenario"]["km_with_gap"] == 1.0
    assert response["delta"]["km_improved"] == 2.0
    assert response["delta"]["median_gap_delta_min"] == -24.5
    assert response["delta"]["worst_gap_delta_min"] == -32.0
    assert response["delta"]["total_minutes_saved"] == 49.0
    conn.close()


def test_whatif_uses_stored_matrix_only_and_leaves_existing_results_intact(
    tmp_path, monkeypatch
):
    conn = build_sample_db(tmp_path / "whatif.db")
    # Store a baseline gap result first; simulation must not modify it.
    stored = compute_gaps(
        "red",
        "day",
        conn,
        corridor_id="corridor-x",
        run_id=RUN_ID,
        write_db=True,
        write_file=False,
        pack_version="2026.12.1",
    )
    before_gap = _table_snapshot(conn, "gap_result")
    before_travel = _table_snapshot(conn, "travel")
    before_run = _table_snapshot(conn, "run")
    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("OSRM call")),
    )
    response = run_whatif(
        _request(changes=[{"hospital_id": "H002", "set_level": 1}]),
        conn=conn,
        pack_version="2026.12.1",
    )
    assert response["scenario"]["median_gap_min"] == 1.5
    assert _table_snapshot(conn, "gap_result") == before_gap
    assert _table_snapshot(conn, "travel") == before_travel
    assert _table_snapshot(conn, "run") == before_run
    # Persisted baseline collection is still the original red day result.
    stored_now = compute_gaps(
        "red",
        "day",
        conn,
        corridor_id="corridor-x",
        run_id=RUN_ID,
        write_db=False,
        write_file=False,
        pack_version="2026.12.1",
    )
    assert stored_now["summary"] == stored["summary"]
    conn.close()


def test_stabilise_min_validated_but_summary_unchanged(tmp_path):
    conn = build_sample_db(tmp_path / "whatif.db")
    base = run_whatif(_request(), conn=conn, pack_version="2026.12.1")
    for minutes in (30, 120):
        response = run_whatif(
            _request(stabilise_min=minutes),
            conn=conn,
            pack_version="2026.12.1",
        )
        assert response == base
    conn.close()


def test_period_and_night_multiplier_are_respected(tmp_path):
    conn = build_sample_db(tmp_path / "whatif.db", speed_night=1.5)
    response = run_whatif(
        _request(
            period="night",
            changes=[{"hospital_id": "H004", "set_level": 1}],
        ),
        conn=conn,
        pack_version="2026.12.1",
    )
    # Base night gaps: 17*1.5=25.5 and 35*1.5=52.5. Scenario: 10*1.5=15,
    # 2*1.5=3. Multipliers are applied per leg in seconds then differenced.
    assert response["base"]["median_gap_min"] == pytest.approx(39.0)
    assert response["base"]["worst_gap_min"] == pytest.approx(52.5)
    assert response["scenario"]["median_gap_min"] == pytest.approx(9.0)
    assert response["scenario"]["worst_gap_min"] == pytest.approx(15.0)
    assert response["delta"]["median_gap_delta_min"] == pytest.approx(-30.0)
    assert response["delta"]["worst_gap_delta_min"] == pytest.approx(-37.5)
    assert response["delta"]["total_minutes_saved"] == pytest.approx(60.0)
    conn.close()


def test_concurrent_simulations_do_not_interfere(tmp_path):
    db_path = tmp_path / "whatif.db"
    conn = build_sample_db(db_path)
    conn.close()
    requests = [
        _request(changes=[]) for _ in range(3)
    ] + [
        _request(changes=[{"hospital_id": "H004", "set_level": 1}]) for _ in range(3)
    ]

    def run(request: dict[str, Any]) -> dict[str, Any]:
        return run_whatif(request, conn=db_path, pack_version="2026.12.1")

    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(run, requests))
    for response in responses[:3]:
        assert response["delta"]["km_improved"] == 0.0
        assert response["base"] == response["scenario"]
    for response in responses[3:]:
        assert response["delta"] == {
            "km_improved": 2.0,
            "median_gap_delta_min": -20.0,
            "worst_gap_delta_min": -25.0,
            "total_minutes_saved": 40.0,
        }


def test_whatif_cli_smoke_runs_against_stored_data(tmp_path, capsys):
    from pipeline.cli import main as cli_main

    db_path = tmp_path / "whatif.db"
    conn = build_sample_db(db_path)
    conn.execute(
        "INSERT INTO pack_release (corridor_id, version, sha256, size_bytes, demo, "
        "rules_version, run_id, built_at, file_path, is_current, published_at) "
        "VALUES ('corridor-x', '2026.12.1', ?, 10, 1, '0.1-demo', ?, "
        "'2026-12-16T09:00:00Z', 'x.json', 1, '2026-12-16T09:00:00Z')",
        ("a" * 64, RUN_ID),
    )
    conn.commit()
    conn.close()
    code = cli_main(
        [
            "whatif",
            "--db",
            str(db_path),
            "--request",
            json.dumps(
                {
                    "corridor": "corridor-x",
                    "category": "red",
                    "period": "day",
                    "changes": [{"hospital_id": "H004", "set_level": 1}],
                    "include_geojson": False,
                }
            ),
        ]
    )
    captured = capsys.readouterr()
    assert code == 0, captured.err
    parsed = json.loads(captured.out)
    assert parsed["delta"] == {
        "km_improved": 2.0,
        "median_gap_delta_min": -20.0,
        "worst_gap_delta_min": -25.0,
        "total_minutes_saved": 40.0,
    }
    assert parsed["geojson"] is None


def test_run_whatif_requires_pack_version_or_release(tmp_path):
    conn = build_sample_db(tmp_path / "whatif.db")
    with pytest.raises(WhatIfError, match="no pack release"):
        run_whatif(_request(), conn=conn)
    conn.execute(
        "INSERT INTO pack_release (corridor_id, version, sha256, size_bytes, demo, "
        "rules_version, run_id, built_at, file_path, is_current, published_at) "
        "VALUES ('corridor-x', '2026.12.1', ?, 10, 1, '0.1-demo', ?, "
        "'2026-12-16T09:00:00Z', 'x.json', 1, '2026-12-16T09:00:00Z')",
        ("a" * 64, RUN_ID),
    )
    conn.commit()
    response = run_whatif(_request(include_geojson=True), conn=conn)
    assert response["geojson"]["meta"]["pack_version"] == "2026.12.1"
    conn.close()


def test_run_whatif_resolves_same_run_across_categories(tmp_path):
    conn = build_sample_db(tmp_path / "whatif.db")
    response = run_whatif(
        _request(category="green", period="day", include_geojson=True),
        conn=conn,
        pack_version="2026.12.1",
    )
    assert response["geojson"]["meta"]["run_id"] == RUN_ID
    # Green base: gap 3m at P0420F, 0m at P0800F.
    assert response["base"]["km_with_gap"] == 1.0
    assert response["delta"]["km_improved"] == 0.0
    conn.close()


@pytest.mark.parametrize(
    ("request_patch", "match"),
    [
        ({"corridor": ""}, "corridor"),
        ({"corridor": 5}, "corridor"),
        ({"category": "blue"}, "category"),
        ({"period": "dusk"}, "period"),
        ({"stabilise_min": 45}, "stabilise_min"),
        ({"stabilise_min": True}, "stabilise_min"),
        ({"include_geojson": "yes"}, "include_geojson"),
        ({"changes": "nope"}, "changes must be a list"),
        ({"unknown": 1}, "unknown field"),
        ({"changes": [{"hospital_id": "H999", "set_level": 1}]}, "unknown hospital"),
        ({"changes": [{"hospital_id": "H001", "set_level": 7}]}, "set_level"),
        ({"changes": [{"hospital_id": "H001", "restore_capability": "xray"}]},
         "restore_capability"),
    ],
)
def test_run_whatif_rejects_invalid_requests(tmp_path, request_patch, match):
    conn = build_sample_db(tmp_path / "whatif.db")
    request = _request(**request_patch)
    with pytest.raises(WhatIfError, match=match):
        run_whatif(request, conn=conn, pack_version="2026.12.1")
    conn.close()


def test_run_whatif_requires_changes_field_and_object_request(tmp_path):
    conn = build_sample_db(tmp_path / "whatif.db")
    request = _request()
    del request["changes"]
    with pytest.raises(WhatIfError, match="changes is required"):
        run_whatif(request, conn=conn, pack_version="2026.12.1")
    with pytest.raises(WhatIfError, match="request must be an object"):
        run_whatif(["bad"], conn=conn, pack_version="2026.12.1")  # type: ignore[arg-type]
    with pytest.raises(WhatIfError, match="no routing run"):
        run_whatif(_request(corridor="missing"), conn=conn, pack_version="2026.12.1")
    conn.close()
