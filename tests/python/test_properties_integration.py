"""Integration, transaction and seeded property tests (Task 14 / M2 testing)."""

from __future__ import annotations

import gzip
import hashlib
import json
import random
from pathlib import Path
from typing import Any

import pytest

from pipeline._common import GapError, PackValidationError
from pipeline.gap import compute_gaps
from pipeline.pack import build, validate
from pipeline.routing import run_routing
from pipeline.whatif import run_whatif
from tests.python._db_helpers import (
    add_h2h,
    add_travel,
    build_sample_db,
)

RUN_ID = "2026-12-16T09-30Z-sample"

CHANGE_CAPABILITIES = ("emergency", "surgery", "ct", "blood")
CATEGORIES = ("red", "yellow", "green")
PERIODS = ("day", "night")


class FakeRoutingClient:
    """Offline OSRM stub matching the synthetic fixture coordinates."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def matrix(self, sources, destinations, *, bearings=None):
        self.calls.append(
            {
                "sources": [dict(item) for item in sources],
                "destinations": [dict(item) for item in destinations],
                "bearings": list(bearings) if bearings is not None else None,
            }
        )
        if len(sources) == 2 and len(destinations) == 4:
            return [
                [(1320.0, 18400.0), (480.0, 6000.0), (300.0, 3500.0), None],
                [(2700.0, 36000.0), (600.0, 8000.0), (900.0, 12000.0), (720.0, 9000.0)],
            ]
        if len(sources) == 4 and destinations == sources:
            return [
                [(0.0, 0.0), (1500.0, 24000.0), (1400.0, 22000.0), (1200.0, 21000.0)],
                [(1600.0, 25000.0), (0.0, 0.0), (1000.0, 15000.0), (1100.0, 16000.0)],
                [(1700.0, 26000.0), (1200.0, 17000.0), (0.0, 0.0), (1300.0, 18000.0)],
                [(1250.0, 21500.0), (1150.0, 16500.0), (1050.0, 15500.0), (0.0, 0.0)],
            ]
        raise AssertionError("unexpected matrix dimensions")


def _snapshot(conn, tables=("run", "travel", "hospital_travel", "hospital",
                            "designation", "gap_result", "pack_release")):
    return {
        table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table}").fetchall()]
        for table in tables
    }


def test_routing_gap_pack_whatif_end_to_end_uses_one_run(tmp_path):
    conn = build_sample_db(tmp_path / "e2e.db", with_run=False)
    speeds = tmp_path / "speeds.yaml"
    speeds.write_text(
        "day: 1.0\nnight: 1.0\nnight_from: '20:00'\nnight_to: '06:00'\n"
        "stabilise_scenarios_min: [30, 120]\nhandover_min: 0\n",
        encoding="utf-8",
    )
    client = FakeRoutingClient()
    routed = run_routing(
        conn,
        "corridor-x",
        run_id="run-e2e-1",
        client=client,
        speeds_path=speeds,
        osm_date="2026-12-01",
    )
    assert routed["travel_rows"] == 7
    assert routed["hospital_travel_rows"] == 12
    assert routed["unreachable_travel"] == ["P0420F->H004"]
    assert len(client.calls) == 2

    gaps = compute_gaps(
        "red",
        "day",
        conn,
        corridor_id="corridor-x",
        run_id="run-e2e-1",
        pack_version="2026.12.1",
        write_db=True,
        write_file=False,
    )
    assert gaps["summary"]["median_gap_min"] == 26.0
    assert gaps["summary"]["worst_gap_min"] == 35.0
    assert gaps["meta"]["run_id"] == "run-e2e-1"

    built = build(
        corridor_id="corridor-x",
        conn=conn,
        run_id="run-e2e-1",
        version="2026.12.1",
        output_dir=tmp_path / "packs",
        built_at="2026-12-16T09:00:00Z",
    )
    raw = Path(built["pack_path"]).read_bytes()
    assert built["manifest"]["sha256"] == hashlib.sha256(raw).hexdigest()
    assert built["manifest"]["size_bytes"] == len(raw)
    assert validate(Path(built["pack_path"]), built["manifest"]) is True
    pack = json.loads(raw.decode("utf-8"))
    assert [point["id"] for point in pack["points"]] == ["P0420F", "P0800F"]
    assert all(cand[0] != "H004" for cand in pack["points"][0]["cands"])

    before = _snapshot(
        conn, ("run", "travel", "hospital_travel", "hospital", "designation",
               "gap_result", "pack_release")
    )
    response = run_whatif(
        {
            "corridor": "corridor-x",
            "category": "red",
            "period": "day",
            "changes": [{"hospital_id": "H004", "set_level": 1}],
            "include_geojson": True,
        },
        conn=conn,
    )
    assert response["base"] == gaps["summary"]
    assert response["scenario"]["median_gap_min"] == 9.5
    assert response["scenario"]["worst_gap_min"] == 17.0
    assert response["delta"] == {
        "km_improved": 1.0,
        "median_gap_delta_min": -16.5,
        "worst_gap_delta_min": -18.0,
        "total_minutes_saved": 33.0,
    }
    assert response["geojson"]["meta"]["run_id"] == "run-e2e-1"
    assert _snapshot(
        conn, ("run", "travel", "hospital_travel", "hospital", "designation",
               "gap_result", "pack_release")
    ) == before
    conn.close()


def test_gap_write_rolls_back_previous_rows_when_insert_fails(tmp_path):
    conn = build_sample_db(tmp_path / "gap-tx.db")
    first = compute_gaps(
        "red",
        "day",
        conn,
        corridor_id="corridor-x",
        run_id=RUN_ID,
        pack_version="2026.12.1",
        write_db=True,
        write_file=False,
    )
    before = _snapshot(conn, ("gap_result",))
    assert len(before["gap_result"]) == 2
    conn.execute(
        "CREATE TRIGGER fail_gap_insert BEFORE INSERT ON gap_result "
        "WHEN NEW.demand_point_id = 'P0800F' "
        "BEGIN SELECT RAISE(ABORT, 'forced gap failure'); END"
    )
    conn.commit()
    with pytest.raises(GapError, match="cannot store gap_result"):
        compute_gaps(
            "red",
            "day",
            conn,
            corridor_id="corridor-x",
            run_id=RUN_ID,
            pack_version="2026.12.1",
            write_db=True,
            write_file=False,
        )
    # Successful baseline rows survive the failed replace transaction.
    assert _snapshot(conn, ("gap_result",)) == before
    conn.execute("DROP TRIGGER fail_gap_insert")
    conn.commit()
    rerun = compute_gaps(
        "red",
        "day",
        conn,
        corridor_id="corridor-x",
        run_id=RUN_ID,
        pack_version="2026.12.1",
        write_db=True,
        write_file=False,
    )
    assert rerun == first
    conn.close()


def test_seeded_random_red_gaps_and_staged_properties(tmp_path):
    rng = random.Random(20261217)
    conn = build_sample_db(tmp_path / "property-gap.db")
    for _iteration in range(6):
        conn.execute("DELETE FROM travel")
        conn.execute("DELETE FROM hospital_travel")
        travel_rows: list[tuple[str, str, int, int]] = []
        h2h_rows: list[tuple[str, str, int, int]] = []
        for point in ("P0420F", "P0800F"):
            base = rng.randint(50, 500)
            # H001 is the only Red L1 destination and is always slower than the
            # H003 emergency baseline, so every valid gap is non-negative.
            times = {
                "H003": base,
                "H002": base + rng.randint(0, 250),
                "H004": base + rng.randint(0, 250),
                "H001": base + rng.randint(50, 2000),
            }
            for hospital_id, seconds in times.items():
                travel_rows.append(
                    (point, hospital_id, seconds, seconds * rng.randint(8, 15))
                )
        for stabiliser in ("H002", "H003", "H004"):
            seconds = rng.randint(50, 2000)
            h2h_rows.append((stabiliser, "H001", seconds, seconds * 10))
        add_travel(conn, travel_rows)
        add_h2h(conn, h2h_rows)
        day_speed = round(rng.uniform(0.5, 1.5), 2)
        night_speed = round(rng.uniform(0.5, 1.5), 2)
        conn.execute(
            "UPDATE run SET speed_day = ?, speed_night = ? WHERE id = ?",
            (day_speed, night_speed, RUN_ID),
        )
        conn.commit()

        for period in PERIODS:
            collection = compute_gaps(
                "red",
                period,
                conn,
                corridor_id="corridor-x",
                run_id=RUN_ID,
                pack_version="2026.12.1",
                write_db=True,
                write_file=False,
            )
            repeated = compute_gaps(
                "red",
                period,
                conn,
                corridor_id="corridor-x",
                run_id=RUN_ID,
                pack_version="2026.12.1",
                write_db=False,
                write_file=False,
            )
            assert collection == repeated
            summary = collection["summary"]
            gaps = [feature["properties"]["gap_min"] for feature in collection["features"]]
            assert summary["total_km"] == 2.0
            assert len(gaps) == 2 and all(gap >= 0.0 for gap in gaps)
            assert summary["worst_gap_min"] >= summary["median_gap_min"] >= 0.0
            assert summary["worst_gap_min"] == pytest.approx(max(gaps))
            assert summary["median_gap_min"] == pytest.approx(sum(gaps) / 2)
            for threshold, field in ((10.0, "km_over_10"),
                                     (20.0, "km_over_20"),
                                     (30.0, "km_over_30")):
                assert summary[field] == pytest.approx(
                    sum(1.0 for gap in gaps if gap > threshold)
                )
            assert (
                summary["total_km"]
                >= summary["km_over_10"]
                >= summary["km_over_20"]
                >= summary["km_over_30"]
                >= 0.0
            )
            assert summary["km_with_gap"] <= summary["total_km"]
            for feature in collection["features"]:
                props = feature["properties"]
                expected_gap = round(
                    (props["suitable_min"] - props["emergency_min"]), 6
                )
                assert props["gap_min"] == pytest.approx(expected_gap, abs=1e-5)

            rows = {
                row["demand_point_id"]: row
                for row in conn.execute(
                    "SELECT * FROM gap_result WHERE run_id = ? AND category = 'red' "
                    "AND period = ?",
                    (RUN_ID, period),
                ).fetchall()
            }
            assert set(rows) == {"P0420F", "P0800F"}
            for row in rows.values():
                assert row["suitable_sec"] > row["emergency_sec"]
                assert row["gap_min"] == pytest.approx(
                    round((row["suitable_sec"] - row["emergency_sec"]) / 60.0, 6)
                )
                assert row["direct_sec"] == row["suitable_sec"]
                assert row["staged_sec_30"] is not None
                assert row["staged_sec_120"] == row["staged_sec_30"] + 90 * 60
                assert row["staged_sec_30"] >= 30 * 60
    conn.close()


def test_seeded_whatif_deltas_are_honest_and_leave_database_unchanged(
    tmp_path, monkeypatch
):
    conn = build_sample_db(tmp_path / "property-whatif.db")
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("network call")),
    )
    baselines = {
        (category, period): compute_gaps(
            category,
            period,
            conn,
            corridor_id="corridor-x",
            run_id=RUN_ID,
            pack_version="2026.12.1",
            write_db=False,
            write_file=False,
        )["summary"]
        for category in CATEGORIES
        for period in PERIODS
    }
    before = _snapshot(conn)
    rng = random.Random(987654321)
    hospitals = ["H001", "H002", "H003", "H004"]
    for _iteration in range(8):
        chosen = rng.sample(hospitals, rng.randint(0, len(hospitals)))
        changes: list[dict[str, Any]] = []
        for hospital_id in chosen:
            if rng.choice((True, False)):
                changes.append(
                    {"hospital_id": hospital_id, "set_level": rng.choice((1, 2, 3))}
                )
            else:
                changes.append(
                    {
                        "hospital_id": hospital_id,
                        "restore_capability": rng.choice(CHANGE_CAPABILITIES),
                    }
                )
        category = rng.choice(CATEGORIES)
        period = rng.choice(PERIODS)
        include_geojson = rng.choice((True, False))
        request = {
            "corridor": "corridor-x",
            "category": category,
            "period": period,
            "changes": changes,
            "include_geojson": include_geojson,
        }
        response = run_whatif(
            request, conn=conn, pack_version="2026.12.1"
        )
        assert response == run_whatif(request, conn=conn, pack_version="2026.12.1")
        assert response["base"] == baselines[(category, period)]
        base_summary = response["base"]
        scenario_summary = response["scenario"]
        delta = response["delta"]
        assert 0.0 <= delta["km_improved"] <= base_summary["total_km"]
        for base_key, delta_key in (
            ("median_gap_min", "median_gap_delta_min"),
            ("worst_gap_min", "worst_gap_delta_min"),
        ):
            base_value = base_summary[base_key]
            scenario_value = scenario_summary[base_key]
            if base_value is None or scenario_value is None:
                assert delta[delta_key] is None
            else:
                assert delta[delta_key] == pytest.approx(
                    scenario_value - base_value, abs=1e-6
                )
        if include_geojson:
            assert response["geojson"]["summary"] == scenario_summary
        else:
            assert response["geojson"] is None
    assert _snapshot(conn) == before
    conn.close()


def test_pack_hash_and_size_match_exact_bytes_for_seeded_builds(tmp_path):
    for index in range(3):
        conn = build_sample_db(tmp_path / f"pack-{index}.db")
        built = build(
            corridor_id="corridor-x",
            conn=conn,
            version="2026.12.1",
            output_dir=tmp_path / f"out-{index}",
            built_at=f"2026-12-16T0{index}:00:00Z",
        )
        raw = Path(built["pack_path"]).read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        assert built["size_bytes"] == len(raw)
        assert built["sha256"] == digest
        assert built["manifest"]["sha256"] == digest
        assert built["compressed_size_bytes"] == len(gzip.compress(raw, mtime=0))
        assert validate(Path(built["pack_path"]), built["manifest"]) is True
        # Formatting-only change alters exact bytes and must fail hash checking.
        copy_path = tmp_path / f"formatted-{index}.json"
        copy_path.write_bytes(raw + b"\n")
        with pytest.raises(PackValidationError, match="sha256"):
            validate(copy_path, built["manifest"])
        conn.close()
