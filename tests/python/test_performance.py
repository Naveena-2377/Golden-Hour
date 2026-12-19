"""Performance, determinism and offline checks (Task 15).

The benchmark used here is a reproducible synthetic 100 km corridor with a
deterministic in-memory OSRM transport.  Numbers are host measurements for
synthetic modelled times, not real road-network timings; the low-cost Android
benchmark remains blocked on M4.
"""

from __future__ import annotations

import copy
import json
import socket
import urllib.request
from pathlib import Path
from typing import Any

from pipeline.select import select
from tests.python.benchmark_pipeline import PACK_VERSION, run_benchmark

FIXTURE_PACK = Path(__file__).resolve().parents[2] / "contracts" / "fixtures" / "pack.sample.json"
NOW = "2026-12-16T10:00:00Z"


def _assert_offline(monkeypatch) -> None:
    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("performance/selection test must not use network or DB")

    monkeypatch.setattr(urllib.request, "urlopen", fail)
    monkeypatch.setattr(socket, "create_connection", fail)


def test_synthetic_benchmark_measures_targets_and_preserves_deterministic_results(
    tmp_path, monkeypatch
):
    _assert_offline(monkeypatch)
    report = run_benchmark(
        tmp_path / "bench",
        selection_iterations=400,
        query_repetitions=3,
    )

    synthetic = report["synthetic"]
    assert synthetic["corridor_km"] == 100.0
    assert synthetic["points_per_dir"] == 100
    assert synthetic["demand_points"] == 200
    assert synthetic["hospitals"] == 20
    assert "synthetic benchmark data" in synthetic["data_kind"]
    assert "not measured road times" in synthetic["times_kind"]

    routing = report["routing"]
    assert routing["top_level_matrix_calls"] == 2
    assert routing["osrm_http_requests"] == 5
    assert routing["max_locations_limit"] == 100
    assert routing["max_locations_per_request"] <= 100
    assert all(stat["coordinates"] <= 100 for stat in routing["request_stats"])
    assert routing["matrix_cells"] == 4400
    assert routing["travel_rows"] == 4000
    assert routing["hospital_travel_rows"] == 380
    assert routing["unreachable_travel"] == 0
    assert routing["unreachable_hospital_travel"] == 0
    assert routing["total_seconds"] > 0
    assert routing["synthetic_transport_seconds"] >= 0

    database = report["database"]
    assert database["travel_rows_read"] == 4000
    assert database["hospital_travel_rows_read"] == 380
    assert database["read_travel_median_ms"] >= 0
    assert database["write_probe_rows"] == 4381
    assert database["write_probe_seconds"] >= 0
    assert any(
        "idx_gap_lookup" in line
        for line in database["query_plans"]["gap_result_lookup"]
    )
    assert database["query_plans"]["travel_by_run"]
    assert database["query_plans"]["hospital_travel_by_run"]

    gaps = report["gaps"]
    summary = gaps["red_day_summary"]
    # Exact seeded summary values; optimizations must not drift results.
    assert summary == {
        "corridor": "corridor-x",
        "category": "red",
        "period": "day",
        "total_km": 200.0,
        "km_with_gap": 159.0,
        "median_gap_min": 10.733333,
        "worst_gap_min": 28.166667,
        "km_over_10": 103.0,
        "km_over_20": 53.0,
        "km_over_30": 0,
    }
    assert gaps["red_day_read_median_ms"] >= 0
    assert gaps["red_day_write_seconds"] >= 0
    assert gaps["all_six_seconds"] > 0
    assert gaps["summary_digest"]

    pack = report["pack"]
    assert pack["raw_bytes"] > 0
    assert pack["compressed_bytes"] > 0
    assert pack["compressed_bytes"] < pack["raw_bytes"]
    assert pack["raw_under_500kb"] is True
    assert pack["compressed_under_500kb"] is True
    assert pack["candidate_pruning_differences"] == 0
    assert pack["build_seconds"] > 0
    assert len(pack["sha256"]) == 64

    selection = report["selection"]
    assert selection["iterations"] == 400
    assert selection["median_ms"] >= 0
    assert selection["median_ms"] < 100.0
    assert selection["p95_ms"] < 100.0
    assert selection["target_under_100ms"] is True
    assert selection["result_digest"]
    assert any("Android" in item for item in report["limitations"])


def test_benchmark_result_digests_are_reproducible_across_runs(tmp_path, monkeypatch):
    _assert_offline(monkeypatch)
    first = run_benchmark(
        tmp_path / "first",
        points_per_dir=20,
        hospitals=6,
        selection_iterations=30,
        query_repetitions=1,
    )
    second = run_benchmark(
        tmp_path / "second",
        points_per_dir=20,
        hospitals=6,
        selection_iterations=30,
        query_repetitions=1,
    )
    assert first["synthetic"] == second["synthetic"]
    assert first["routing"]["travel_rows"] == second["routing"]["travel_rows"]
    assert first["routing"]["hospital_travel_rows"] == second["routing"]["hospital_travel_rows"]
    assert first["routing"]["osrm_http_requests"] == second["routing"]["osrm_http_requests"]
    assert first["routing"]["request_stats"] == second["routing"]["request_stats"]
    assert first["gaps"]["red_day_summary"] == second["gaps"]["red_day_summary"]
    assert first["gaps"]["summary_digest"] == second["gaps"]["summary_digest"]
    assert first["pack"]["raw_bytes"] == second["pack"]["raw_bytes"]
    assert first["pack"]["compressed_bytes"] == second["pack"]["compressed_bytes"]
    assert first["pack"]["sha256"] == second["pack"]["sha256"]
    assert first["selection"]["result_digest"] == second["selection"]["result_digest"]


def test_python_selection_is_offline_deterministic_and_non_mutating(monkeypatch):
    _assert_offline(monkeypatch)
    pack = json.loads(FIXTURE_PACK.read_text(encoding="utf-8"))
    assert pack["version"] == PACK_VERSION or pack["version"].startswith("2026.")
    pack_before = copy.deepcopy(pack)
    point = pack["points"][0]
    point_before = copy.deepcopy(point)
    exceptions: list[dict[str, Any]] = []
    first = select("red", point, pack, exceptions, NOW, "day")
    for _ in range(200):
        result = select("red", point, pack, exceptions, NOW, "day")
        assert result == first
    assert pack == pack_before
    assert point == point_before
    assert exceptions == []
    assert first["plan"]
