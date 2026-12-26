"""Isolated tests for the gap engine and stretch detector (M2-05 / Tasks 7-8)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from pipeline._common import GapError
from pipeline.gap import (
    compute_all_gaps,
    compute_gaps,
    stretches,
)
from tests.python._db_helpers import (
    SAMPLE_H2H,
    SAMPLE_TRAVEL,
    add_corridor,
    add_demand_point,
    add_exception,
    add_h2h,
    add_hospital,
    add_rule_set,
    add_run,
    add_sample_hospitals,
    add_sample_points,
    add_source,
    add_travel,
    build_sample_db,
    coord_at_km,
    network_rows,
    open_db,
    point_id,
    rules_from_yaml,
)

ROOT = Path(__file__).resolve().parents[2]
GAP_FIXTURE = ROOT / "contracts" / "fixtures" / "gaps.sample.geojson"
RUN_ID = "2026-12-16T09-30Z-sample"


def _feature(km: float, direction: str, gap: float | None) -> dict[str, Any]:
    return {
        "type": "Feature",
        "geometry": {
            "type": "LineString",
            "coordinates": [[80.0, 12.0], [80.01, 12.01]],
        },
        "properties": {
            "point_id": point_id(km, direction),
            "km": float(km),
            "dir": direction,
            "category": "red",
            "period": "day",
            "gap_min": gap,
            "emergency_id": "H003",
            "emergency_min": 5.0,
            "suitable_id": "H001" if gap is not None else None,
            "suitable_min": None if gap is None else 5.0 + gap,
            "black_spot": None,
        },
    }


def _collection(features: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "summary": {},
        "meta": {},
        "features": features,
    }


# ---------------------------------------------------------------------------
# Contract fixture / red day computation


def test_compute_gaps_red_day_matches_frozen_fixture(tmp_path):
    conn = build_sample_db(tmp_path / "gap.db")
    output_dir = tmp_path / "gaps"
    collection = compute_gaps(
        "red",
        "day",
        conn,
        corridor_id="corridor-x",
        run_id=RUN_ID,
        output_dir=output_dir,
        pack_version="2026.12.1",
    )

    fixture = json.loads(GAP_FIXTURE.read_text(encoding="utf-8"))
    assert collection["type"] == "FeatureCollection"
    assert collection["summary"] == fixture["summary"]
    assert collection["meta"] == fixture["meta"]

    assert len(collection["features"]) == 2
    by_id = {f["properties"]["point_id"]: f for f in collection["features"]}
    assert set(by_id) == {"P0420F", "P0800F"}
    p42 = by_id["P0420F"]["properties"]
    p80 = by_id["P0800F"]["properties"]
    assert p42["gap_min"] == 17.0
    assert p42["emergency_id"] == "H003" and p42["emergency_min"] == 5.0
    assert p42["suitable_id"] == "H001" and p42["suitable_min"] == 22.0
    assert p42["black_spot"] is None
    assert p80["gap_min"] == 35.0
    assert p80["emergency_id"] == "H002" and p80["emergency_min"] == 10.0
    assert p80["suitable_id"] == "H001" and p80["suitable_min"] == 45.0

    # LineString coordinates are lon-first and ordered in travel direction.
    for feature in collection["features"]:
        coords = feature["geometry"]["coordinates"]
        assert feature["geometry"]["type"] == "LineString"
        assert len(coords) >= 2
        assert 76 <= coords[0][0] <= 81 and 7 <= coords[0][1] <= 14

    # Output file is written under output_dir/corridor/category_period.geojson.
    target = output_dir / "corridor-x" / "red_day.geojson"
    assert target.exists()
    on_disk = json.loads(target.read_text(encoding="utf-8"))
    assert on_disk == collection

    # DB rows: adjusted period seconds and direct/staged columns.
    rows = conn.execute(
        "SELECT * FROM gap_result WHERE run_id = ? AND category = 'red' "
        "AND period = 'day' ORDER BY demand_point_id",
        (RUN_ID,),
    ).fetchall()
    assert len(rows) == 2
    row42, row80 = rows  # P0420F before P0800F
    assert row42["demand_point_id"] == "P0420F"
    assert (row42["emergency_id"], row42["emergency_sec"]) == ("H003", 300)
    assert (row42["suitable_id"], row42["suitable_sec"]) == ("H001", 1320)
    assert row42["gap_min"] == pytest.approx(17.0)
    assert row42["direct_sec"] == 1320
    assert row42["staged_sec_30"] == 3500  # 300 + 1800 + 0 + 1400
    assert row42["staged_sec_120"] == 8900  # 300 + 7200 + 0 + 1400

    assert row80["demand_point_id"] == "P0800F"
    assert (row80["emergency_id"], row80["emergency_sec"]) == ("H002", 600)
    assert (row80["suitable_id"], row80["suitable_sec"]) == ("H001", 2700)
    assert row80["gap_min"] == pytest.approx(35.0)
    assert row80["direct_sec"] == 2700
    assert row80["staged_sec_30"] == 3720  # 720 + 1800 + 0 + 1200
    assert row80["staged_sec_120"] == 9120  # 720 + 7200 + 0 + 1200
    conn.close()


def test_red_staged_scenarios_follow_speeds_handover_and_period_multiplier(tmp_path):
    db_path = tmp_path / "gap.db"
    conn = build_sample_db(db_path, speed_day=1.5, speed_night=1.25)
    speeds_path = tmp_path / "speeds.yaml"
    speeds_path.write_text(
        "day: 1.5\nnight: 1.25\nnight_from: '20:00'\nnight_to: '06:00'\n"
        "stabilise_scenarios_min: [30, 120]\nhandover_min: 0.5\n",
        encoding="utf-8",
    )
    day = compute_gaps(
        "red",
        "day",
        conn,
        corridor_id="corridor-x",
        run_id=RUN_ID,
        speeds_path=speeds_path,
        write_db=False,
        write_file=False,
        pack_version="2026.12.1",
    )
    assert day["summary"]["worst_gap_min"] == pytest.approx(52.5)
    assert day["summary"]["median_gap_min"] == pytest.approx(39.0)

    # write_db was false; inspect returned features for adjusted minute values.
    p42 = next(f for f in day["features"] if f["properties"]["point_id"] == "P0420F")
    p80 = next(f for f in day["features"] if f["properties"]["point_id"] == "P0800F")
    # Base 300->450s (7.5m), 1320->1980s (33m), gap 25.5m.
    assert p42["properties"]["emergency_min"] == pytest.approx(7.5)
    assert p42["properties"]["suitable_min"] == pytest.approx(33.0)
    assert p42["properties"]["gap_min"] == pytest.approx(25.5)
    # Base 600->900s (15m), 2700->4050s (67.5m), gap 52.5m.
    assert p80["properties"]["gap_min"] == pytest.approx(52.5)

    night = compute_gaps(
        "red",
        "night",
        conn,
        corridor_id="corridor-x",
        run_id=RUN_ID,
        speeds_path=speeds_path,
        write_db=True,
        write_file=False,
        pack_version="2026.12.1",
    )
    # 300*1.25=375, 1320*1.25=1650 => gap (1275)/60=21.25
    # 600*1.25=750, 2700*1.25=3375 => gap 2625/60=43.75
    assert night["summary"]["median_gap_min"] == pytest.approx(32.5)
    assert night["summary"]["worst_gap_min"] == pytest.approx(43.75)
    rows = {
        row["demand_point_id"]: row
        for row in conn.execute(
            "SELECT * FROM gap_result WHERE category = 'red' AND period = 'night'"
        ).fetchall()
    }
    # handover 0.5 min = 30 seconds.
    assert rows["P0420F"]["staged_sec_30"] == 375 + 1800 + 30 + 1750
    assert rows["P0420F"]["staged_sec_120"] == 375 + 7200 + 30 + 1750
    assert rows["P0420F"]["direct_sec"] == 1650
    # P0800F best staged is via H004 (900 -> L1 3375 plus h2h H004->H001 1500).
    assert rows["P0800F"]["staged_sec_30"] == 900 + 1800 + 30 + 1500
    assert rows["P0800F"]["staged_sec_120"] == 900 + 7200 + 30 + 1500
    conn.close()


def test_half_away_rounding_of_adjusted_leg_times(tmp_path):
    db_path = tmp_path / "round.db"
    conn = build_sample_db(
        db_path,
        travel={
            "P0420F": {
                "H001": (1320, 18400),
                # 295 * 1.5 = 442.5 -> 443 half-away (banker's would give 442)
                "H002": (480, 6000),
                "H003": (295, 3500),
                "H004": (900, 12000),
            },
            "P0800F": {
                "H001": (2700, 36000),
                "H002": (600, 8000),
                "H003": (900, 12000),
                "H004": (720, 9000),
            },
        },
        speed_day=1.5,
    )
    collection = compute_gaps(
        "red",
        "day",
        conn,
        corridor_id="corridor-x",
        run_id=RUN_ID,
        pack_version="2026.12.1",
        write_db=False,
        write_file=False,
    )
    p42 = next(f for f in collection["features"] if f["properties"]["point_id"] == "P0420F")
    # suitable 1320*1.5=1980 exact; emergency 295*1.5=442.5 -> 443.
    assert p42["properties"]["emergency_min"] == pytest.approx(443 / 60, abs=1e-6)
    assert p42["properties"]["suitable_min"] == pytest.approx(33.0)
    assert p42["properties"]["gap_min"] == pytest.approx((1980 - 443) / 60, abs=1e-6)
    conn.close()


def test_fractional_gap_minutes_and_even_median(tmp_path):
    db_path = tmp_path / "frac.db"
    conn = build_sample_db(
        db_path,
        travel={
            "P0420F": {"H001": (1320, 1), "H002": (500, 1), "H003": (300, 1),
                       "H004": (900, 1)},
            "P0800F": {"H001": (2700, 1), "H002": (600, 1), "H003": (900, 1),
                       "H004": (720, 1)},
        },
    )
    collection = compute_gaps(
        "red",
        "day",
        conn,
        corridor_id="corridor-x",
        run_id=RUN_ID,
        pack_version="2026.12.1",
        write_db=False,
        write_file=False,
    )
    p42 = next(f for f in collection["features"] if f["properties"]["point_id"] == "P0420F")
    # (1320 - 300)/60 = 17 exactly; change to 290 for a repeating fraction.
    assert p42["properties"]["gap_min"] == pytest.approx(17.0)
    # Recompute with 290s emergency baseline: 1030/60 = 17.166666...
    conn.execute("UPDATE travel SET seconds = 290 WHERE from_id='P0420F' AND hospital_id='H003'")
    conn.commit()
    collection = compute_gaps(
        "red",
        "day",
        conn,
        corridor_id="corridor-x",
        run_id=RUN_ID,
        pack_version="2026.12.1",
        write_db=False,
        write_file=False,
    )
    p42 = next(f for f in collection["features"] if f["properties"]["point_id"] == "P0420F")
    assert p42["properties"]["gap_min"] == pytest.approx(round(1030 / 60, 6))
    # Even count median averages the two middle values (fixture: 17 and 35).
    assert collection["summary"]["median_gap_min"] == pytest.approx(
        (1030 / 60 + 35.0) / 2, abs=1e-6
    )
    conn.close()


# ---------------------------------------------------------------------------
# Direct vs staged planning scenarios (Task 13 / M2-08)


def test_direct_route_unavailable_keeps_direct_null_while_h2h_staged_stays_known(
    tmp_path,
):
    conn = build_sample_db(tmp_path / "staged-direct-missing.db")
    conn.execute(
        "DELETE FROM travel WHERE from_id = 'P0420F' AND hospital_id = 'H001'"
    )
    conn.commit()
    compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_db=True, write_file=False,
    )
    rows = {
        row["demand_point_id"]: row
        for row in conn.execute(
            "SELECT * FROM gap_result WHERE category='red' AND period='day'"
        ).fetchall()
    }
    p42 = rows["P0420F"]
    assert p42["suitable_id"] is None and p42["suitable_sec"] is None
    assert p42["gap_min"] is None
    assert p42["direct_sec"] is None
    # Staged travel still works from the stored point->stabiliser and h2h legs:
    # best is H003 (L2): 300 + 1800 + 0 + 1400 = 3500.
    assert p42["staged_sec_30"] == 3500
    assert p42["staged_sec_120"] == 8900
    assert rows["P0800F"]["direct_sec"] == 2700
    assert rows["P0800F"]["staged_sec_30"] == 3720
    conn.close()


def test_missing_second_leg_route_leaves_staged_unknown_without_fallback(tmp_path):
    conn = build_sample_db(tmp_path / "staged-leg2-missing.db")
    conn.execute("DELETE FROM hospital_travel")
    conn.commit()
    compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_db=True, write_file=False,
    )
    rows = {
        row["demand_point_id"]: row
        for row in conn.execute(
            "SELECT * FROM gap_result WHERE category='red' AND period='day'"
        ).fetchall()
    }
    for row in rows.values():
        assert row["direct_sec"] is not None
        assert row["staged_sec_30"] is None
        assert row["staged_sec_120"] is None

    # Supplying only one second-leg route fills staged times from that leg and
    # not from the missing stabiliser->L1 routes.
    add_h2h(conn, [("H004", "H001", 1200, 21000)])
    conn.commit()
    compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_db=True, write_file=False,
    )
    rows = {
        row["demand_point_id"]: row
        for row in conn.execute(
            "SELECT * FROM gap_result WHERE category='red' AND period='day'"
        ).fetchall()
    }
    assert rows["P0420F"]["staged_sec_30"] == 900 + 1800 + 1200
    assert rows["P0420F"]["staged_sec_120"] == 900 + 7200 + 1200
    assert rows["P0800F"]["staged_sec_30"] == 720 + 1800 + 1200
    assert rows["P0800F"]["staged_sec_120"] == 720 + 7200 + 1200
    conn.close()


def test_missing_stabilise_or_definitive_candidate_leaves_staged_null(tmp_path):
    # No stabilise levels configured: direct L1 stays known, staged is unknown.
    conn = build_sample_db(tmp_path / "staged-no-stab.db")
    body = json.loads(
        conn.execute("SELECT body FROM rule_set WHERE version='0.1-demo'").fetchone()[0]
    )
    body["destination"]["red"]["stabilise_levels"] = []
    conn.execute(
        "UPDATE rule_set SET body = ? WHERE version='0.1-demo'", (json.dumps(body),)
    )
    conn.commit()
    compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_db=True, write_file=False,
    )
    rows = {
        row["demand_point_id"]: row
        for row in conn.execute(
            "SELECT * FROM gap_result WHERE category='red' AND period='day'"
        ).fetchall()
    }
    assert rows["P0420F"]["direct_sec"] == 1320
    assert rows["P0420F"]["staged_sec_30"] is None
    assert rows["P0420F"]["staged_sec_120"] is None
    conn.close()

    # No definitive L1 destination: both direct and staged are unknown.
    conn = build_sample_db(tmp_path / "staged-no-l1.db")
    conn.execute("UPDATE designation SET level = 2 WHERE hospital_id = 'H001'")
    conn.commit()
    collection = compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_db=True, write_file=False,
    )
    rows = {
        row["demand_point_id"]: row
        for row in conn.execute(
            "SELECT * FROM gap_result WHERE category='red' AND period='day'"
        ).fetchall()
    }
    for row in rows.values():
        assert row["gap_min"] is None
        assert row["direct_sec"] is None
        assert row["staged_sec_30"] is None
        assert row["staged_sec_120"] is None
    assert collection["summary"]["median_gap_min"] is None
    conn.close()


def test_missing_handover_assumption_uses_labelled_zero_placeholder(tmp_path):
    conn = build_sample_db(tmp_path / "staged-handover-default.db")
    without_handover = tmp_path / "speeds-no-handover.yaml"
    without_handover.write_text(
        "day: 1.0\nnight: 1.0\nnight_from: '20:00'\nnight_to: '06:00'\n"
        "stabilise_scenarios_min: [30, 120]\n",
        encoding="utf-8",
    )
    compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", speeds_path=without_handover,
        write_db=True, write_file=False,
    )
    rows = {
        row["demand_point_id"]: row
        for row in conn.execute(
            "SELECT * FROM gap_result WHERE category='red' AND period='day'"
        ).fetchall()
    }
    assert rows["P0420F"]["staged_sec_30"] == 300 + 1800 + 0 + 1400
    assert rows["P0420F"]["staged_sec_120"] == 300 + 7200 + 0 + 1400
    # Repository assumption file labels the placeholder explicitly.
    config_text = (ROOT / "config" / "speeds.yaml").read_text(encoding="utf-8")
    assert "handover_min: 0" in config_text
    assert "Handover placeholder" in config_text
    conn.close()


@pytest.mark.parametrize(
    ("speeds_body", "match"),
    [
        (
            (
                "day: 1.0\nnight: 1.0\nnight_from: '20:00'\nnight_to: '06:00'\n"
                "stabilise_scenarios_min: [30, 45]\n"
            ),
            "must be 30 or 120",
        ),
        (
            (
                "day: 1.0\nnight: 1.0\nnight_from: '20:00'\nnight_to: '06:00'\n"
                "stabilise_scenarios_min: []\n"
            ),
            "non-empty list",
        ),
        (
            (
                "day: 1.0\nnight: 1.0\nnight_from: '20:00'\nnight_to: '06:00'\n"
                "stabilise_scenarios_min: [true]\n"
            ),
            "must be 30 or 120",
        ),
        (
            (
                "day: 1.0\nnight: 1.0\nnight_from: '20:00'\nnight_to: '06:00'\n"
                "stabilise_scenarios_min: [30, 120]\nhandover_min: -1\n"
            ),
            "speeds.handover_min must be non-negative",
        ),
        (
            (
                "day: 1.0\nnight: 1.0\nnight_from: '20:00'\nnight_to: '06:00'\n"
                "stabilise_scenarios_min: [30, 120]\nhandover_min: soon\n"
            ),
            "speeds.handover_min must be a finite number",
        ),
    ],
)
def test_invalid_staged_scenario_duration_or_handover_is_rejected(
    tmp_path, speeds_body, match
):
    conn = build_sample_db(tmp_path / "staged-invalid.db")
    speeds = tmp_path / "bad-speeds.yaml"
    speeds.write_text(speeds_body, encoding="utf-8")
    with pytest.raises(GapError, match=match):
        compute_gaps(
            "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
            pack_version="2026.12.1", speeds_path=speeds,
            write_db=False, write_file=False,
        )
    conn.close()


def test_staged_fixed_durations_and_handover_are_not_period_multiplied(tmp_path):
    conn = build_sample_db(
        tmp_path / "staged-multiplier.db", speed_day=2.0, speed_night=4.0
    )
    speeds = tmp_path / "speeds.yaml"
    speeds.write_text(
        "day: 2.0\nnight: 4.0\nnight_from: '20:00'\nnight_to: '06:00'\n"
        "stabilise_scenarios_min: [30, 120]\nhandover_min: 0.5\n",
        encoding="utf-8",
    )
    for period in ("day", "night"):
        compute_gaps(
            "red", period, conn, corridor_id="corridor-x", run_id=RUN_ID,
            pack_version="2026.12.1", speeds_path=speeds,
            write_db=True, write_file=False,
        )
    rows = {
        (row["period"], row["demand_point_id"]): row
        for row in conn.execute("SELECT * FROM gap_result").fetchall()
    }
    # Day 2x on travel legs only, fixed 1800/7200 and handover 30:
    # P0420F best staged via H003: 300*2 + 1800 + 30 + 1400*2 = 5230.
    assert rows[("day", "P0420F")]["staged_sec_30"] == 600 + 1800 + 30 + 2800
    assert rows[("day", "P0420F")]["staged_sec_120"] == 600 + 7200 + 30 + 2800
    assert rows[("day", "P0420F")]["direct_sec"] == 1320 * 2
    # Night 4x on travel legs only: 1200 + 1800 + 30 + 5600 = 8630.
    assert rows[("night", "P0420F")]["staged_sec_30"] == 1200 + 1800 + 30 + 5600
    assert rows[("night", "P0420F")]["staged_sec_120"] == 1200 + 7200 + 30 + 5600
    assert rows[("night", "P0420F")]["direct_sec"] == 1320 * 4
    # P0800F best staged via H004: day 720*2+1800+30+1200*2=5670.
    assert rows[("day", "P0800F")]["staged_sec_30"] == 720 * 2 + 1800 + 30 + 1200 * 2
    assert rows[("night", "P0800F")]["staged_sec_30"] == 720 * 4 + 1800 + 30 + 1200 * 4
    conn.close()


def test_identical_direct_and_staged_times_are_both_stored_independently(tmp_path):
    travel = copy.deepcopy(SAMPLE_TRAVEL)
    h2h = copy.deepcopy(SAMPLE_H2H)
    travel["P0420F"]["H001"] = (2100, 29400)
    travel["P0420F"]["H003"] = (100, 1400)
    h2h["H003"]["H001"] = (200, 2800)
    conn = build_sample_db(tmp_path / "staged-identical.db", travel=travel, h2h=h2h)
    for _ in range(2):
        compute_gaps(
            "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
            pack_version="2026.12.1", write_db=True, write_file=False,
        )
    row = conn.execute(
        "SELECT * FROM gap_result WHERE demand_point_id='P0420F' "
        "AND category='red' AND period='day'"
    ).fetchone()
    # Direct point->L1 = 2100; staged via H003 = 100 + 1800 + 0 + 200 = 2100.
    assert row["direct_sec"] == 2100
    assert row["staged_sec_30"] == 2100
    assert row["staged_sec_120"] == 100 + 7200 + 0 + 200
    conn.close()


def test_configured_stabilise_subset_and_duplicate_order(tmp_path):
    conn = build_sample_db(tmp_path / "staged-subset.db")
    subset = tmp_path / "speeds-subset.yaml"
    subset.write_text(
        "day: 1.0\nnight: 1.0\nnight_from: '20:00'\nnight_to: '06:00'\n"
        "stabilise_scenarios_min: [30]\nhandover_min: 0\n",
        encoding="utf-8",
    )
    compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", speeds_path=subset,
        write_db=True, write_file=False,
    )
    row = conn.execute(
        "SELECT * FROM gap_result WHERE demand_point_id='P0420F' "
        "AND category='red' AND period='day'"
    ).fetchone()
    assert row["staged_sec_30"] == 3500
    assert row["staged_sec_120"] is None

    ordered = tmp_path / "speeds-ordered.yaml"
    ordered.write_text(
        "day: 1.0\nnight: 1.0\nnight_from: '20:00'\nnight_to: '06:00'\n"
        "stabilise_scenarios_min: [120, 30, 120]\nhandover_min: 0\n",
        encoding="utf-8",
    )
    compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", speeds_path=ordered,
        write_db=True, write_file=False,
    )
    row = conn.execute(
        "SELECT * FROM gap_result WHERE demand_point_id='P0420F' "
        "AND category='red' AND period='day'"
    ).fetchone()
    assert row["staged_sec_30"] == 3500
    assert row["staged_sec_120"] == 8900
    conn.close()


# ---------------------------------------------------------------------------
# Categories, planning rules and periods


def test_yellow_and_green_use_planning_preferred_group_not_select_fallback(tmp_path):
    conn = build_sample_db(tmp_path / "gap.db")
    yellow = compute_gaps(
        "yellow", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_db=False, write_file=False,
    )
    by_id = {f["properties"]["point_id"]: f["properties"] for f in yellow["features"]}
    # P0420F: preferred gov L2/L3 = H002 (L3 gov, 480) vs emergency H003 300
    # => 3 min. P0800F: H002 600 is itself the emergency baseline => 0 min.
    assert by_id["P0420F"]["suitable_id"] == "H002"
    assert by_id["P0420F"]["emergency_id"] == "H003"
    assert by_id["P0420F"]["gap_min"] == pytest.approx(3.0)
    assert by_id["P0800F"]["suitable_id"] == "H002"
    assert by_id["P0800F"]["emergency_id"] == "H002"
    assert by_id["P0800F"]["gap_min"] == pytest.approx(0.0)
    assert yellow["summary"]["total_km"] == 2.0
    assert yellow["summary"]["km_with_gap"] == 1.0  # zero gap is not "with gap"
    assert yellow["summary"]["median_gap_min"] == pytest.approx(1.5)
    assert yellow["summary"]["worst_gap_min"] == pytest.approx(3.0)
    assert yellow["summary"]["km_over_10"] == 0.0  # strict > 10

    # DB rows for non-red keep direct/staged NULL.
    rows = conn.execute(
        "SELECT * FROM gap_result WHERE category='yellow' AND period='day'"
    ).fetchall()
    # write_db False => none stored.
    assert rows == []

    green = compute_gaps(
        "green", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_db=True, write_file=False,
    )
    by_id = {f["properties"]["point_id"]: f["properties"] for f in green["features"]}
    # Green prefers gov levels 1-3: H002 (L3 gov, 480) is nearest.
    assert by_id["P0420F"]["suitable_id"] == "H002"
    assert by_id["P0420F"]["gap_min"] == pytest.approx(3.0)
    assert by_id["P0800F"]["gap_min"] == pytest.approx(0.0)
    stored = conn.execute(
        "SELECT * FROM gap_result WHERE category='green' AND period='day' "
        "ORDER BY demand_point_id"
    ).fetchall()
    assert len(stored) == 2
    for row in stored:
        assert row["direct_sec"] is None
        assert row["staged_sec_30"] is None
        assert row["staged_sec_120"] is None
    conn.close()


def test_yellow_prefer_ownership_comes_from_rules(tmp_path):
    path = tmp_path / "rule_override.db"
    conn = open_db(path)
    add_source(conn)
    add_corridor(conn)
    rules = rules_from_yaml()
    rules["destination"]["yellow"] = {
        "prefer": {"ownership": "private", "levels": [2, 3]}
    }
    add_rule_set(conn, rules=rules)
    add_sample_points(conn)
    add_sample_hospitals(conn)
    add_run(conn)
    travel_rows, h2h_rows = network_rows()
    add_travel(conn, travel_rows)
    add_h2h(conn, h2h_rows)
    conn.commit()

    yellow = compute_gaps(
        "yellow", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_db=False, write_file=False,
    )
    by_id = {f["properties"]["point_id"]: f["properties"] for f in yellow["features"]}
    # Private L2 H003 is itself the emergency baseline -> zero gap.
    assert by_id["P0420F"]["suitable_id"] == "H003"
    assert by_id["P0420F"]["gap_min"] == pytest.approx(0.0)
    assert by_id["P0800F"]["suitable_id"] == "H003"
    assert by_id["P0800F"]["emergency_id"] == "H002"  # 600 < H003 900
    assert by_id["P0800F"]["gap_min"] == pytest.approx(5.0)
    conn.close()


def test_runtime_exceptions_are_ignored_by_planning_gap(tmp_path):
    conn = build_sample_db(tmp_path / "gap.db")
    # Exception would exclude H003 in runtime select, but planning baseline is fixed.
    add_exception(conn, hospital_id="H003", capability="emergency")
    conn.commit()
    collection = compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_db=False, write_file=False,
    )
    p42 = next(f for f in collection["features"] if f["properties"]["point_id"] == "P0420F")
    assert p42["properties"]["emergency_id"] == "H003"
    assert p42["properties"]["gap_min"] == pytest.approx(17.0)
    conn.close()


# ---------------------------------------------------------------------------
# Null gaps / missing baselines / negative-gap safety


def test_missing_suitable_destination_stores_nulls_and_excludes_from_stats(tmp_path):
    conn = build_sample_db(tmp_path / "gap.db")
    # Preferred gov L2/L3 hospitals lose emergency capability -> no suitable
    # destination for Yellow. Emergency baseline still exists (H003; P0800F->H001).
    conn.execute("UPDATE hospital SET is_emergency = 0 WHERE id IN ('H002','H004')")
    conn.commit()
    collection = compute_gaps(
        "yellow", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_file=False,
    )
    assert collection["summary"]["total_km"] == 2.0
    assert collection["summary"]["km_with_gap"] == 0.0
    assert collection["summary"]["km_over_10"] == 0.0
    assert collection["summary"]["median_gap_min"] is None
    assert collection["summary"]["worst_gap_min"] is None
    for feature in collection["features"]:
        props = feature["properties"]
        assert props["gap_min"] is None
        assert props["suitable_id"] is None
        assert props["suitable_min"] is None
        assert props["emergency_id"] in {"H001", "H003"}
        assert props["emergency_min"] is not None
    rows = conn.execute(
        "SELECT * FROM gap_result WHERE category='yellow' AND period='day'"
    ).fetchall()
    assert len(rows) == 2
    for row in rows:
        assert row["suitable_id"] is None
        assert row["suitable_sec"] is None
        assert row["gap_min"] is None
        assert row["emergency_id"] is not None
        assert row["emergency_sec"] is not None
    conn.close()


def test_missing_emergency_baseline_stores_null_emergency_and_gap(tmp_path):
    conn = build_sample_db(tmp_path / "gap.db")
    conn.execute("UPDATE hospital SET is_emergency = 0")
    conn.commit()
    collection = compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_file=False,
    )
    assert collection["summary"]["median_gap_min"] is None
    assert collection["summary"]["worst_gap_min"] is None
    assert collection["summary"]["total_km"] == 2.0
    assert collection["summary"]["km_with_gap"] == 0.0
    for feature in collection["features"]:
        props = feature["properties"]
        assert props["emergency_id"] is None
        assert props["emergency_min"] is None
        assert props["suitable_id"] is None
        assert props["gap_min"] is None
        # Contract type GapProperties declares emergency_id string/non-null;
        # this null is the honest representation and is flagged for contract change.
    conn.close()


def test_zero_gap_counts_as_known_but_not_km_with_gap(tmp_path):
    conn = build_sample_db(tmp_path / "gap.db")
    # Make H001 the emergency baseline too and suitable -> gap 0 at both points.
    travel = {
        "P0420F": {"H001": (1320, 1), "H002": (1500, 1), "H003": (1400, 1),
                   "H004": (1250, 1)},
        "P0800F": {"H001": (2700, 1), "H002": (3000, 1), "H003": (2800, 1),
                   "H004": (2600, 1)},
    }
    conn.execute("DELETE FROM travel")
    rows, _ = network_rows(travel, {})
    add_travel(conn, rows)
    # Ensure only H001 is emergency; other emergency flags off.
    conn.execute("UPDATE hospital SET is_emergency = CASE WHEN id='H001' THEN 1 ELSE 0 END")
    conn.commit()
    collection = compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_db=False, write_file=False,
    )
    assert all(f["properties"]["gap_min"] == 0.0 for f in collection["features"])
    summary = collection["summary"]
    assert summary["median_gap_min"] == 0.0
    assert summary["worst_gap_min"] == 0.0
    assert summary["km_with_gap"] == 0.0
    assert summary["km_over_10"] == 0.0
    conn.close()


def test_negative_gap_raises_gap_error_instead_of_clamping(tmp_path):
    path = tmp_path / "negative.db"
    conn = open_db(path)
    add_source(conn)
    add_corridor(conn)
    rules = rules_from_yaml()
    # Remove emergency requirement from Red so a non-emergency L1 can be
    # "suitable" and faster than the emergency baseline -> inconsistent data.
    rules["required_capabilities"]["red"] = ["surgery", "ct", "blood"]
    add_rule_set(conn, rules=rules)
    add_sample_points(conn)
    add_sample_hospitals(conn)
    conn.execute("UPDATE hospital SET is_emergency = 0 WHERE id = 'H001'")
    conn.commit()
    add_run(conn)
    travel = copy.deepcopy(SAMPLE_TRAVEL)
    travel["P0420F"]["H001"] = (100, 1)
    travel_rows, h2h_rows = network_rows(travel, SAMPLE_H2H)
    add_travel(conn, travel_rows)
    add_h2h(conn, h2h_rows)
    conn.commit()
    with pytest.raises(GapError, match="negative gap"):
        compute_gaps(
            "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
            pack_version="2026.12.1", write_db=False, write_file=False,
        )
    conn.close()


# ---------------------------------------------------------------------------
# Geometry, both directions, endpoints, partial km


def test_both_directions_endpoints_and_r_segment_geometry(tmp_path):
    conn = build_sample_db(tmp_path / "gap.db")
    # Add R at km 50 and two endpoint points that add no km:
    # F at km_max=100 and R at km_min=0.
    add_demand_point(conn, km=50.0, direction="R")
    add_demand_point(conn, km=100.0, direction="F")
    add_demand_point(conn, km=0.0, direction="R")
    conn.commit()
    extra_points = ["P0500R", "P1000F", "P0000R"]
    extra_travel = []
    for pid in extra_points:
        for hid, (seconds, metres) in SAMPLE_TRAVEL["P0420F"].items():
            extra_travel.append((pid, hid, seconds, metres))
    add_travel(conn, extra_travel)
    conn.commit()

    collection = compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_db=True, write_file=False,
    )
    # 3 real 1 km segments: P0420F, P0800F, P0050R. Endpoints add no km/features.
    assert collection["summary"]["total_km"] == 3.0
    assert collection["summary"]["km_with_gap"] == 3.0
    assert len(collection["features"]) == 3
    assert [f["properties"]["point_id"] for f in collection["features"]] == [
        "P0420F", "P0800F", "P0500R",
    ]
    # DB still stores gap_result rows for every demand point, including endpoints.
    rows = conn.execute(
        "SELECT demand_point_id FROM gap_result WHERE category='red' AND period='day'"
    ).fetchall()
    assert len(rows) == 5
    assert {row["demand_point_id"] for row in rows} == {
        "P0420F", "P0800F", "P0500R", "P0000R", "P1000F",
    }

    features = {f["properties"]["point_id"]: f for f in collection["features"]}
    r_coords = features["P0500R"]["geometry"]["coordinates"]
    r_start_km50 = coord_at_km(50.0)
    r_end_km49 = coord_at_km(49.0)
    # R segment runs from km 50 backwards to km 49.
    assert r_coords[0][0] == pytest.approx(r_start_km50[1], abs=1e-5)
    assert r_coords[0][1] == pytest.approx(r_start_km50[0], abs=1e-5)
    assert r_coords[-1][0] == pytest.approx(r_end_km49[1], abs=1e-5)
    assert r_coords[-1][1] == pytest.approx(r_end_km49[0], abs=1e-5)
    conn.close()


def test_partial_km_segment_length_and_weighted_summary(tmp_path):
    conn = build_sample_db(tmp_path / "partial.db")
    # Corridor bounds 0..100.5 so F at km 100 creates a 0.5 km partial segment.
    conn.execute("UPDATE corridor SET km_max = 100.5 WHERE id='corridor-x'")
    # Add F at km 100.0 (P1000F) and R at km 0.5? ID P0005R segment [-0.5,0.5]
    # clipped to 0 -> 0.5 km partial segment.
    add_demand_point(conn, km=100.0, direction="F")
    add_demand_point(conn, km=0.5, direction="R")
    conn.commit()
    extra_travel = []
    for pid in ("P1000F", "P0005R"):
        for hid, (seconds, metres) in SAMPLE_TRAVEL["P0420F"].items():
            extra_travel.append((pid, hid, seconds, metres))
    add_travel(conn, extra_travel)
    conn.commit()
    collection = compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_db=False, write_file=False,
    )
    # 1 + 1 + 0.5 (km100 F) + 0.5 (km0.5 R partial clipped)= 3.0 km.
    assert collection["summary"]["total_km"] == pytest.approx(3.0)
    assert collection["summary"]["km_with_gap"] == pytest.approx(3.0)
    assert collection["summary"]["km_over_10"] == pytest.approx(3.0)
    conn.close()


def test_geojson_stored_in_reverse_order_is_reoriented(tmp_path):
    conn = build_sample_db(tmp_path / "reverse.db")
    # Store geometry coordinates reversed; engine must orient km increasing.
    row = conn.execute("SELECT geojson FROM corridor WHERE id='corridor-x'").fetchone()
    geojson = json.loads(row["geojson"])
    geojson["coordinates"] = list(reversed(geojson["coordinates"]))
    conn.execute(
        "UPDATE corridor SET geojson = ? WHERE id='corridor-x'",
        (json.dumps(geojson),),
    )
    conn.commit()
    collection = compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_db=False, write_file=False,
    )
    feature = next(
        f for f in collection["features"] if f["properties"]["point_id"] == "P0420F"
    )
    coords = feature["geometry"]["coordinates"]
    start = coord_at_km(42.0)
    end = coord_at_km(43.0)
    assert coords[0][0] == pytest.approx(start[1], abs=1e-5)
    assert coords[0][1] == pytest.approx(start[0], abs=1e-5)
    assert coords[-1][0] == pytest.approx(end[1], abs=1e-5)
    assert coords[-1][1] == pytest.approx(end[0], abs=1e-5)
    conn.close()


# ---------------------------------------------------------------------------
# Metadata / idempotence / all category-period runs / errors


def test_pack_version_meta_resolution_prefers_explicit_then_run_then_current(tmp_path):
    conn = build_sample_db(tmp_path / "gap.db")
    # No pack release -> explicit version is required, metadata is never invented.
    with pytest.raises(GapError, match="no pack release"):
        compute_gaps(
            "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
            write_db=False, write_file=False,
        )
    # Insert release linked to the run; meta resolves it.
    conn.execute(
        "INSERT INTO pack_release (corridor_id, version, sha256, size_bytes, demo, "
        "rules_version, run_id, built_at, file_path, is_current, published_at) "
        "VALUES ('corridor-x', '2026.12.1', ?, 10, 1, '0.1-demo', ?, "
        "'2026-12-16T09:00:00Z', 'x.json', 1, '2026-12-16T09:00:00Z')",
        ("a" * 64, RUN_ID),
    )
    conn.commit()
    inferred = compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        write_db=False, write_file=False,
    )
    assert inferred["meta"]["pack_version"] == "2026.12.1"
    explicit = compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2099.01.7", write_db=False, write_file=False,
    )
    assert explicit["meta"]["pack_version"] == "2099.01.7"
    conn.close()


def test_recompute_is_idempotent_and_only_replaces_target_combo(tmp_path):
    conn = build_sample_db(tmp_path / "gap.db")
    first = compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_db=True, write_file=False,
    )
    compute_gaps(
        "red", "night", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_db=True, write_file=False,
    )
    second = compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_db=True, write_file=False,
    )
    assert first == second
    day_count = conn.execute(
        "SELECT COUNT(*) FROM gap_result WHERE category='red' AND period='day'"
    ).fetchone()[0]
    night_count = conn.execute(
        "SELECT COUNT(*) FROM gap_result WHERE category='red' AND period='night'"
    ).fetchone()[0]
    assert day_count == 2 and night_count == 2
    conn.close()


def test_compute_all_gaps_produces_six_combinations(tmp_path):
    conn = build_sample_db(tmp_path / "gap.db")
    output_dir = tmp_path / "gaps"
    results = compute_all_gaps(
        "corridor-x", conn=conn, run_id=RUN_ID, output_dir=output_dir,
        pack_version="2026.12.1",
    )
    assert set(results) == {
        "red_day", "red_night", "yellow_day", "yellow_night",
        "green_day", "green_night",
    }
    for key, collection in results.items():
        assert collection["summary"]["total_km"] == 2.0
        category, period = key.split("_")
        assert collection["summary"]["category"] == category
        assert collection["summary"]["period"] == period
        assert (output_dir / "corridor-x" / f"{key}.geojson").exists()
    assert conn.execute("SELECT COUNT(*) FROM gap_result").fetchone()[0] == 12
    conn.close()


def test_synthetic_flag_detection_and_override(tmp_path):
    conn = build_sample_db(
        tmp_path / "realish.db", source_name="Official health department"
    )
    detected = compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", write_db=False, write_file=False,
    )
    assert detected["meta"]["synthetic"] is False
    forced = compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        pack_version="2026.12.1", synthetic=True, write_db=False, write_file=False,
    )
    assert forced["meta"]["synthetic"] is True
    conn.close()


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        ({"category": "blue", "period": "day"}, "invalid category"),
        ({"category": "red", "period": "dawn"}, "invalid period"),
        ({"category": "red", "period": "day", "run_id": "missing-run"}, "run not found"),
        ({"category": "red", "period": "day", "corridor_id": "other"}, "no routing run"),
        ({"category": "red", "period": "day", "pack_version": ""}, "pack_version"),
        (
            {
                "category": "red",
                "period": "day",
                "pack_version": "2026.12.1",
                "synthetic": "yes",
            },
            "synthetic",
        ),
    ],
)
def test_compute_gaps_input_validation(tmp_path, kwargs, match):
    conn = build_sample_db(tmp_path / "gap.db")
    category = kwargs.pop("category")
    period = kwargs.pop("period")
    with pytest.raises(GapError, match=match):
        compute_gaps(
            category, period, conn, write_db=False, write_file=False, **kwargs
        )
    conn.close()


def test_incomplete_run_is_rejected(tmp_path):
    conn = build_sample_db(tmp_path / "gap.db")
    conn.execute(
        "UPDATE run SET notes = ? WHERE id = ?",
        (json.dumps({"complete": False}), RUN_ID),
    )
    conn.commit()
    with pytest.raises(GapError, match="incomplete"):
        compute_gaps(
            "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
            pack_version="2026.12.1", write_db=False, write_file=False,
        )
    conn.close()


def test_invalid_run_notes_json_is_rejected(tmp_path):
    conn = build_sample_db(tmp_path / "gap.db")
    conn.execute(
        "UPDATE run SET notes = ? WHERE id = ?",
        ('{"complete": false', RUN_ID),
    )
    conn.commit()
    with pytest.raises(GapError, match="notes are invalid JSON"):
        compute_gaps(
            "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
            pack_version="2026.12.1", write_db=False, write_file=False,
        )
    conn.close()


def test_travel_reference_or_value_errors_are_gap_errors(tmp_path):
    conn = build_sample_db(tmp_path / "gap.db")
    # An unchecked hospital exists and is referenced by travel, but is gated
    # out of the planning hospital set -> explicit GapError, never silently used.
    add_hospital(
        conn, "H999", lat=12.93, lon=80.08, level=2, ownership="private",
        coords_checked=0,
    )
    add_travel(conn, [("P0420F", "H999", 200, 2000)])
    conn.commit()
    with pytest.raises(GapError, match="unknown/gated-out"):
        compute_gaps(
            "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
            pack_version="2026.12.1", write_db=False, write_file=False,
        )
    conn.close()

    conn2 = build_sample_db(tmp_path / "gap2.db")
    conn2.execute(
        "UPDATE travel SET seconds = -5 WHERE from_id='P0420F' AND hospital_id='H001'"
    )
    conn2.commit()
    with pytest.raises(GapError, match="non-negative"):
        compute_gaps(
            "red", "day", conn2, corridor_id="corridor-x", run_id=RUN_ID,
            pack_version="2026.12.1", write_db=False, write_file=False,
        )
    conn2.close()


def test_missing_rules_config_or_invalid_rules(tmp_path):
    conn = build_sample_db(tmp_path / "gap.db")
    conn.execute("DELETE FROM rule_set")
    conn.commit()
    bad_rules = tmp_path / "bad_rules.yaml"
    bad_rules.write_text("version: '0.1-demo'\nstatus: draft\n", encoding="utf-8")
    with pytest.raises(GapError):
        compute_gaps(
            "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
            pack_version="2026.12.1", rules_path=bad_rules,
            write_db=False, write_file=False,
        )
    # A config missing version/status still loads from DB if present; explicit
    # version mismatch via a different run references missing rule set.
    conn.execute(
        "INSERT INTO run (id, corridor_id, started_at, osm_date, engine, speed_day, "
        "speed_night, stabilise_min, rules_version, notes) VALUES "
        "('bad-rules-run', 'corridor-x', '2026-12-16T10:00:00Z', '2026-12-01', "
        "'osrm', 1.0, 1.0, 30, 'missing-version', '{\"complete\":true}')"
    )
    conn.commit()
    with pytest.raises(GapError):
        compute_gaps(
            "red", "day", conn, corridor_id="corridor-x", run_id="bad-rules-run",
            pack_version="2026.12.1", write_db=False, write_file=False,
        )
    conn.close()


# ---------------------------------------------------------------------------
# Stretches (Task 8)


def test_stretches_merges_contiguous_and_sorts_by_max_gap_desc():
    features = [
        _feature(11, "F", 35.0),
        _feature(50, "R", 15.0),
        _feature(10, "F", 20.0),
        _feature(14, "F", 40.0),
        _feature(12, "F", 10.0),
        _feature(13, "F", None),  # null gap breaks the chain
        _feature(51, "R", 15.0),
        _feature(50, "F", 15.0),
        _feature(20, "F", 15.0),  # threshold equality qualifies
        _feature(22, "F", 15.0),  # missing km 21 separates
        _feature(5, "F", 9.999),  # below threshold
    ]
    result = stretches(_collection(features), 10)
    assert result == [
        {
            "dir": "F", "km_from": 14.0, "km_to": 15.0, "length_km": 1.0,
            "max_gap_min": 40.0, "mean_gap_min": 40.0,
        },
        {
            "dir": "F", "km_from": 10.0, "km_to": 13.0, "length_km": 3.0,
            "max_gap_min": 35.0, "mean_gap_min": pytest.approx((20 + 35 + 10) / 3),
        },
        {
            "dir": "F", "km_from": 20.0, "km_to": 21.0, "length_km": 1.0,
            "max_gap_min": 15.0, "mean_gap_min": 15.0,
        },
        {
            "dir": "F", "km_from": 22.0, "km_to": 23.0, "length_km": 1.0,
            "max_gap_min": 15.0, "mean_gap_min": 15.0,
        },
        {
            "dir": "F", "km_from": 50.0, "km_to": 51.0, "length_km": 1.0,
            "max_gap_min": 15.0, "mean_gap_min": 15.0,
        },
        {
            "dir": "R", "km_from": 49.0, "km_to": 51.0, "length_km": 2.0,
            "max_gap_min": 15.0, "mean_gap_min": 15.0,
        },
    ]


def test_stretches_null_break_and_boundary_segments():
    features = [
        _feature(0, "F", 25.0),
        _feature(1, "F", None),
        _feature(2, "F", 25.0),
        _feature(99, "F", 30.0),
        _feature(0, "R", 25.0),
    ]
    result = stretches(_collection(features), 25)
    # threshold >= includes exact equality; km 99 segment runs to corridor end 100.
    assert result == [
        {
            "dir": "F", "km_from": 99.0, "km_to": 100.0, "length_km": 1.0,
            "max_gap_min": 30.0, "mean_gap_min": 30.0,
        },
        {
            "dir": "F", "km_from": 0.0, "km_to": 1.0, "length_km": 1.0,
            "max_gap_min": 25.0, "mean_gap_min": 25.0,
        },
        {
            "dir": "F", "km_from": 2.0, "km_to": 3.0, "length_km": 1.0,
            "max_gap_min": 25.0, "mean_gap_min": 25.0,
        },
        {
            "dir": "R", "km_from": -1.0, "km_to": 0.0, "length_km": 1.0,
            "max_gap_min": 25.0, "mean_gap_min": 25.0,
        },
    ]


def test_stretches_duplicates_unsorted_and_no_qualifying():
    features = [
        _feature(30, "F", 12.0),
        _feature(30, "F", 12.0),  # exact duplicate
        _feature(30, "F", 18.0),  # conflicting duplicate -> conservative max
        _feature(31, "F", 12.0),
        _feature(40, "F", 5.0),
    ]
    result = stretches(_collection(features), 10)
    assert len(result) == 1
    assert result[0]["dir"] == "F"
    assert result[0]["km_from"] == 30.0
    assert result[0]["km_to"] == 32.0
    assert result[0]["length_km"] == 2.0
    assert result[0]["max_gap_min"] == 18.0
    assert result[0]["mean_gap_min"] == pytest.approx((18 + 12) / 2)
    assert stretches(_collection([_feature(40, "F", 5.0)]), 10) == []
    assert stretches(_collection([_feature(40, "F", None)]), 0) == []
    assert stretches(_collection([]), 0) == []


def test_stretches_threshold_zero_includes_zero_gaps():
    features = [
        _feature(1, "F", 0.0),
        _feature(2, "F", 0.0),
        _feature(3, "F", None),
    ]
    result = stretches(_collection(features), 0)
    assert result == [
        {
            "dir": "F", "km_from": 1.0, "km_to": 3.0, "length_km": 2.0,
            "max_gap_min": 0.0, "mean_gap_min": 0.0,
        }
    ]


def test_stretches_on_computed_geojson_file(tmp_path):
    conn = build_sample_db(tmp_path / "gap.db")
    output_dir = tmp_path / "gaps"
    compute_gaps(
        "red", "day", conn, corridor_id="corridor-x", run_id=RUN_ID,
        output_dir=output_dir, pack_version="2026.12.1",
    )
    path = output_dir / "corridor-x" / "red_day.geojson"
    result = stretches(path, 10)
    assert [s["dir"] for s in result] == ["F", "F"]
    assert result[0]["km_from"] == 80.0 and result[0]["max_gap_min"] == 35.0
    assert result[1]["km_from"] == 42.0 and result[1]["max_gap_min"] == 17.0
    # Equality threshold includes the 17-minute segment.
    at_17 = stretches(path, 17)
    assert len(at_17) == 2
    assert len(stretches(path, 17.01)) == 1
    conn.close()


@pytest.mark.parametrize(
    "collection",
    [
        [],
        {"type": "FeatureCollection"},
        {"features": "nope"},
        {"features": [{"type": "Feature"}]},
        {"features": [{"properties": {"dir": "X", "km": 1, "gap_min": 5}}]},
        {"features": [{"properties": {"dir": "F", "km": "1", "gap_min": 5}}]},
        {"features": [{"properties": {"dir": "F", "km": 1, "gap_min": "5"}}]},
        {"features": [{"properties": {"dir": "F", "km": 1, "gap_min": -1}}]},
        {"features": [{"properties": {"dir": "F", "km": float("nan"), "gap_min": 5}}]},
    ],
)
def test_stretches_rejects_malformed_collections(collection):
    with pytest.raises(GapError):
        stretches(collection, 10)


@pytest.mark.parametrize("min_gap", [-1, float("nan"), float("inf"), "10", True, None])
def test_stretches_rejects_invalid_min_gap(min_gap):
    with pytest.raises(GapError):
        stretches(_collection([]), min_gap)  # type: ignore[arg-type]


def test_stretches_missing_file_is_gap_error(tmp_path):
    with pytest.raises(GapError, match="cannot read"):
        stretches(tmp_path / "missing.geojson", 10)
