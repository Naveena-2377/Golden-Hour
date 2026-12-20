"""Placeholder day/night speed assumptions and traceability (Task 11 / M2-09)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pipeline._common import (
    PLACEHOLDER_SPEED_MULTIPLIER,
    SPEED_ASSUMPTION_WARNING,
    load_speeds_config,
    speed_assumption_warnings,
)
from pipeline.gap import compute_gaps
from pipeline.pack import build, validate
from pipeline.select import SelectionInputError, select
from tests.python._db_helpers import build_sample_db

ROOT = Path(__file__).resolve().parents[2]
RUN_ID = "2026-12-16T09-30Z-sample"


def test_repository_speed_config_is_labelled_placeholder_assumptions():
    config_text = (ROOT / "config" / "speeds.yaml").read_text(encoding="utf-8")
    assert "PLACEHOLDER" in config_text
    assert "not calibrated" in config_text
    assert "calibration" in config_text.lower()
    assert "M2-09" in config_text and "Task 11" in config_text

    speeds = load_speeds_config()
    assert speeds["day"] == PLACEHOLDER_SPEED_MULTIPLIER == 1.0
    assert speeds["night"] == PLACEHOLDER_SPEED_MULTIPLIER == 1.0
    assert speeds["stabilise_scenarios_min"] == [30, 120]
    assert speeds["handover_min"] == 0


def test_speed_assumption_warning_only_while_both_multipliers_are_placeholder():
    assert speed_assumption_warnings(1.0, 1.0) == [SPEED_ASSUMPTION_WARNING]
    assert "placeholder" in SPEED_ASSUMPTION_WARNING
    assert "M1 road-leg observations" in SPEED_ASSUMPTION_WARNING
    assert speed_assumption_warnings(1.0, 1.2) == []
    assert speed_assumption_warnings(1.2, 1.0) == []
    assert speed_assumption_warnings(1.25, 1.5) == []


def test_gap_analysis_applies_multipliers_without_modifying_base_travel(tmp_path):
    conn = build_sample_db(
        tmp_path / "speed-assumptions.db", speed_day=1.5, speed_night=1.25
    )
    travel_before = conn.execute(
        "SELECT from_id, hospital_id, seconds, metres, run_id FROM travel ORDER BY 1, 2"
    ).fetchall()
    h2h_before = conn.execute(
        "SELECT from_hospital, to_hospital, seconds, metres, run_id "
        "FROM hospital_travel ORDER BY 1, 2"
    ).fetchall()

    day = compute_gaps(
        "red",
        "day",
        conn,
        corridor_id="corridor-x",
        run_id=RUN_ID,
        pack_version="2026.12.1",
        write_db=True,
        write_file=False,
    )
    night = compute_gaps(
        "red",
        "night",
        conn,
        corridor_id="corridor-x",
        run_id=RUN_ID,
        pack_version="2026.12.1",
        write_db=True,
        write_file=False,
    )

    assert day["meta"]["assumptions"] == {
        "speed_day": 1.5,
        "speed_night": 1.25,
        "stabilise_min": [30, 120],
    }
    assert night["meta"]["assumptions"] == day["meta"]["assumptions"]

    rows = {
        (row["period"], row["demand_point_id"]): row
        for row in conn.execute(
            "SELECT * FROM gap_result WHERE run_id = ? AND category = 'red'",
            (RUN_ID,),
        )
    }
    # P0420F day: direct 1320*1.5=1980; staged30 300*1.5+1800+1400*1.5=4350.
    assert rows[("day", "P0420F")]["direct_sec"] == 1980
    assert rows[("day", "P0420F")]["staged_sec_30"] == 4350
    assert rows[("day", "P0420F")]["staged_sec_120"] == 300 * 1.5 + 7200 + 1400 * 1.5
    # Night uses the run's night multiplier on both travel legs only.
    assert rows[("night", "P0420F")]["direct_sec"] == 1320 * 1.25
    assert rows[("night", "P0420F")]["staged_sec_30"] == 300 * 1.25 + 1800 + 1400 * 1.25

    travel_after = conn.execute(
        "SELECT from_id, hospital_id, seconds, metres, run_id FROM travel ORDER BY 1, 2"
    ).fetchall()
    h2h_after = conn.execute(
        "SELECT from_hospital, to_hospital, seconds, metres, run_id "
        "FROM hospital_travel ORDER BY 1, 2"
    ).fetchall()
    assert travel_after == travel_before
    assert h2h_after == h2h_before
    conn.close()


def test_placeholder_warnings_in_gap_and_pack_reports_are_consistent(tmp_path):
    conn = build_sample_db(tmp_path / "placeholder-report.db")
    gap_report: dict[str, object] = {}
    pack_report: dict[str, object] = {}
    gap = compute_gaps(
        "red",
        "day",
        conn,
        corridor_id="corridor-x",
        run_id=RUN_ID,
        pack_version="2026.12.1",
        write_db=False,
        write_file=False,
        report=gap_report,
    )
    result = build(
        "corridor-x",
        conn=conn,
        run_id=RUN_ID,
        version="2026.12.5",
        output_dir=tmp_path / "packs",
        built_at="2026-12-16T09:00:00Z",
        report=pack_report,
    )
    assert gap["meta"]["assumptions"]["speed_day"] == 1.0
    assert gap["meta"]["assumptions"]["speed_night"] == 1.0
    assert SPEED_ASSUMPTION_WARNING in gap_report["warnings"]
    assert SPEED_ASSUMPTION_WARNING in pack_report["warnings"]

    pack = json.loads(Path(result["pack_path"]).read_text(encoding="utf-8"))
    assert pack["speed"]["day"] == 1.0
    assert pack["speed"]["night"] == 1.0
    assert validate(result["pack_path"], result["manifest_path"], conn=conn) is True
    conn.close()


@pytest.fixture()
def pack() -> dict:
    return json.loads((ROOT / "contracts" / "fixtures" / "pack.sample.json").read_text(encoding="utf-8"))


def test_select_applies_period_multiplier_to_second_leg_once(pack):
    pack["speed"]["day"] = 1.5
    pack["speed"]["night"] = 2.0
    point = next(p for p in pack["points"] if p["id"] == "P0800F")
    result = select("red", point, pack, [], "2026-12-16T12:00:00Z", "day")
    # Plan is the Level 1 hospital; the stabilise hospital H002 is an option whose
    # transfer to H001 uses the stored h2h (1500s). The multiplier applies once.
    assert result["reason"] == "L1_NEAREST"
    assert result["plan"][0]["hospital_id"] == "H001"
    assert result["plan"][0]["seconds"] == 4050  # 2700 * 1.5
    option = result["stabilise_option"]
    assert option["hospital_id"] == "H002"
    assert option["seconds"] == 900  # 600 * 1.5
    assert option["transfer"] == {
        "hospital_id": "H001",
        "from": "H002",
        "seconds": 2250,  # 1500 * 1.5, applied exactly once
        "metres": 24000,
    }
    night_result = select(
        "red", point, pack, [], "2026-12-16T12:00:00Z", "night"
    )
    assert night_result["stabilise_option"]["seconds"] == 1200  # 600 * 2.0
    assert night_result["stabilise_option"]["transfer"]["seconds"] == 3000  # 1500 * 2.0

    pack["speed"]["day"] = 0
    with pytest.raises(SelectionInputError, match="finite positive"):
        select("red", point, pack, [], "2026-12-16T12:00:00Z", "day")
