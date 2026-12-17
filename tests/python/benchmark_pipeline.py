"""Reproducible synthetic performance benchmark for the M2 pipeline (Task 15).

This benchmark is deliberately offline and synthetic.  It never contacts a
real OSRM server and never replaces the real M1 corridor data.  The fake OSRM
transport produces deterministic durations/distances from haversine distances
so request batching, validation and database behaviour can be measured
reproducibly; the numbers are not measurements of a real road network.

Typical usage::

    .venv\\Scripts\\python -m tests.python.benchmark_pipeline
    .venv\\Scripts\\python -m tests.python.benchmark_pipeline --pretty
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import pathlib
import platform
import sqlite3
import statistics
import sys
import tempfile
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs

BENCH_ROOT = pathlib.Path(__file__).resolve().parents[2]
if str(BENCH_ROOT) not in sys.path:  # pragma: no cover - direct execution helper
    sys.path.insert(0, str(BENCH_ROOT))

from pipeline._common import haversine_m
from pipeline.gap import compute_all_gaps, compute_gaps
from pipeline.pack import build
from pipeline.routing import OSRMTableClient, run_routing
from pipeline.select import select
from tests.python import _db_helpers as db_helpers

DEFAULT_CORRIDOR_KM = 100.0
DEFAULT_POINTS_PER_DIR = 100
DEFAULT_HOSPITALS = 20
BENCH_RUN_ID = "bench-2026-12-17T00-00Z"
PACK_VERSION = "2026.12.1"
BUILT_AT = "2026-12-17T00:00:00Z"
OSM_DATE = "2026-12-01"
RULES_VERSION = "0.1-demo"
NOW = "2026-12-17T00:00:00Z"
OSRM_MAX_LOCATIONS = 100


class SyntheticTransport:
    """Deterministic offline OSRM /table transport with request accounting."""

    def __init__(self) -> None:
        self.calls = 0
        self.request_stats: list[dict[str, int]] = []
        self.request_seconds = 0.0
        self.matrix_cells = 0

    def __call__(self, url: str, _timeout: float) -> dict[str, Any]:
        started = time.perf_counter()
        self.calls += 1
        path_part, _, query = url.partition("?")
        coord_text = path_part.split("/table/v1/", 1)[1].split("/", 1)[1]
        coords = [
            (float(pair.split(",")[0]), float(pair.split(",")[1]))
            for pair in coord_text.split(";")
        ]
        params = parse_qs(query)
        source_indices = [int(value) for value in params["sources"][0].split(";")]
        destination_indices = [
            int(value) for value in params["destinations"][0].split(";")
        ]
        self.matrix_cells += len(source_indices) * len(destination_indices)
        self.request_stats.append(
            {
                "coordinates": len(coords),
                "sources": len(source_indices),
                "destinations": len(destination_indices),
            }
        )
        durations: list[list[float]] = []
        distances: list[list[float]] = []
        for source_index in source_indices:
            src_lon, src_lat = coords[source_index]
            duration_row: list[float] = []
            distance_row: list[float] = []
            for destination_index in destination_indices:
                dst_lon, dst_lat = coords[destination_index]
                if source_index == destination_index:
                    metres = 0.0
                    seconds = 0.0
                else:
                    route_metres = haversine_m(
                        src_lon, src_lat, dst_lon, dst_lat
                    )
                    # 1.25 road-network detour factor at an assumed 41.4 km/h.
                    metres = route_metres * 1.25
                    seconds = metres / 11.5
                duration_row.append(round(seconds, 1))
                distance_row.append(round(metres, 1))
            durations.append(duration_row)
            distances.append(distance_row)
        response = {
            "code": "Ok",
            "durations": durations,
            "distances": distances,
            "sources": [
                {"location": list(coords[index]), "distance": 0.0}
                for index in source_indices
            ],
            "destinations": [
                {"location": list(coords[index]), "distance": 0.0}
                for index in destination_indices
            ],
        }
        self.request_seconds += time.perf_counter() - started
        return response


def _point_kms(points_per_dir: int, corridor_km: float) -> tuple[list[float], list[float]]:
    """Return (F kms, R kms) so both directions emit full 1 km segments."""
    if points_per_dir == 100 and corridor_km == 100.0:
        forward = [float(km) for km in range(100)]
        reverse = [float(km) for km in range(1, 101)]
        return forward, reverse
    step = corridor_km / points_per_dir
    forward = [round(step * index, 3) for index in range(points_per_dir)]
    reverse = [round(corridor_km - step * index, 3) for index in range(1, points_per_dir + 1)]
    return forward, reverse


def _hospital_levels(count: int) -> list[int]:
    """About 20% Level 1, 40% Level 2, 40% Level 3 for the synthetic corridor."""
    if count <= 0:
        raise ValueError("hospitals must be positive")
    level1 = max(1, round(count * 0.2))
    level2 = max(1, round(count * 0.4))
    levels = [1] * level1 + [2] * level2
    levels.extend([3] * (count - len(levels)))
    return levels[:count]


def build_benchmark_db(
    path: pathlib.Path,
    *,
    corridor_km: float = DEFAULT_CORRIDOR_KM,
    points_per_dir: int = DEFAULT_POINTS_PER_DIR,
    hospitals: int = DEFAULT_HOSPITALS,
) -> sqlite3.Connection:
    """Create a deterministic synthetic 100 km two-direction corridor database."""
    conn = db_helpers.open_db(path)
    db_helpers.add_source(conn, name="Synthetic benchmark source (not real data)")
    db_helpers.add_corridor(conn, km_max=corridor_km)
    db_helpers.add_rule_set(conn)
    levels = _hospital_levels(hospitals)
    for index, level in enumerate(levels):
        hospital_id = f"H{index + 1:03d}"
        km = 5.0 + index * ((corridor_km - 10.0) / max(1, hospitals - 1))
        lat, lon = db_helpers.coord_at_km(km, km_max=corridor_km)
        lat += 0.004 * math.sin(index + 1)
        lon += 0.004 * math.cos(index + 1)
        ownership = "private" if index % 3 == 0 else "gov"
        db_helpers.add_hospital(
            conn,
            hospital_id,
            lat=lat,
            lon=lon,
            level=level,
            ownership=ownership,
        )
    forward_kms, reverse_kms = _point_kms(points_per_dir, corridor_km)
    for km in forward_kms:
        db_helpers.add_demand_point(
            conn,
            km=km,
            direction="F",
            lat=db_helpers.coord_at_km(km, km_max=corridor_km)[0],
            lon=db_helpers.coord_at_km(km, km_max=corridor_km)[1],
        )
    for km in reverse_kms:
        db_helpers.add_demand_point(
            conn,
            km=km,
            direction="R",
            lat=db_helpers.coord_at_km(km, km_max=corridor_km)[0],
            lon=db_helpers.coord_at_km(km, km_max=corridor_km)[1],
        )
    conn.commit()
    return conn


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        raise ValueError("percentile requires at least one value")
    index = min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1)
    return ordered[max(0, index)]


def _query_plan(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...]) -> list[str]:
    return [
        str(row[3])
        for row in conn.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
    ]


def run_benchmark(
    workspace: str | pathlib.Path | None = None,
    *,
    corridor_km: float = DEFAULT_CORRIDOR_KM,
    points_per_dir: int = DEFAULT_POINTS_PER_DIR,
    hospitals: int = DEFAULT_HOSPITALS,
    selection_iterations: int = 1200,
    query_repetitions: int = 5,
) -> dict[str, Any]:
    """Run the synthetic benchmark and return a JSON-serialisable report."""
    root = (
        pathlib.Path(workspace)
        if workspace is not None
        else pathlib.Path(tempfile.mkdtemp(prefix="golden-hour-bench-"))
    )
    root.mkdir(parents=True, exist_ok=True)
    db_path = root / "bench.db"
    conn = build_benchmark_db(
        db_path,
        corridor_km=corridor_km,
        points_per_dir=points_per_dir,
        hospitals=hospitals,
    )

    transport = SyntheticTransport()
    client = OSRMTableClient(
        "http://127.0.0.1:5000",
        transport=transport,
        max_retries=0,
        max_locations=OSRM_MAX_LOCATIONS,
    )
    routing_started = time.perf_counter()
    routed = run_routing(
        conn,
        "corridor-x",
        run_id=BENCH_RUN_ID,
        client=client,
        osm_date=OSM_DATE,
        engine="synthetic-offline-transport (not real OSRM)",
    )
    routing_seconds = time.perf_counter() - routing_started

    # Single gap collection incl. its idempotent DB write.
    gap_red_day_started = time.perf_counter()
    red_day = compute_gaps(
        "red",
        "day",
        conn,
        corridor_id="corridor-x",
        run_id=BENCH_RUN_ID,
        pack_version=PACK_VERSION,
        write_db=True,
        write_file=False,
    )
    gap_red_day_seconds = time.perf_counter() - gap_red_day_started

    # Read-only gap recomputation (median) to expose compute + query cost
    # without SQLite write/commit variance.
    read_only_times: list[float] = []
    for _ in range(max(1, query_repetitions)):
        started = time.perf_counter()
        recomputed = compute_gaps(
            "red",
            "day",
            conn,
            corridor_id="corridor-x",
            run_id=BENCH_RUN_ID,
            pack_version=PACK_VERSION,
            write_db=False,
            write_file=False,
        )
        read_only_times.append(time.perf_counter() - started)
    if recomputed != red_day:
        raise AssertionError("read-only gap recomputation differs from written result")

    all_gaps_started = time.perf_counter()
    all_gaps = compute_all_gaps(
        "corridor-x",
        conn=conn,
        run_id=BENCH_RUN_ID,
        pack_version=PACK_VERSION,
        write_db=True,
        write_file=False,
    )
    all_gaps_seconds = time.perf_counter() - all_gaps_started
    if len(all_gaps) != 6:
        raise AssertionError("expected all 3 categories x 2 periods gap collections")

    # Isolated SQLite write timing for the stored matrix rows.
    travel_rows = [
        tuple(row)
        for row in conn.execute(
            "SELECT from_id, hospital_id, seconds, metres FROM travel WHERE run_id = ?",
            (BENCH_RUN_ID,),
        ).fetchall()
    ]
    h2h_rows = [
        tuple(row)
        for row in conn.execute(
            "SELECT from_hospital, to_hospital, seconds, metres "
            "FROM hospital_travel WHERE run_id = ?",
            (BENCH_RUN_ID,),
        ).fetchall()
    ]
    read_select_sql = (
        "SELECT from_id, hospital_id, seconds, metres FROM travel WHERE run_id = ?"
    )
    read_select_times: list[float] = []
    for _ in range(max(1, query_repetitions)):
        started = time.perf_counter()
        rows = conn.execute(read_select_sql, (BENCH_RUN_ID,)).fetchall()
        read_select_times.append(time.perf_counter() - started)
        if len(rows) != len(travel_rows):
            raise AssertionError("travel read count changed during benchmark")

    write_run_id = "bench-write-probe"
    write_started = time.perf_counter()
    with conn:
        conn.execute(
            "INSERT INTO run (id, corridor_id, started_at, osm_date, engine, "
            "speed_day, speed_night, stabilise_min, rules_version, notes) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                write_run_id,
                "corridor-x",
                BUILT_AT,
                OSM_DATE,
                "benchmark-write-probe",
                1.0,
                1.0,
                30,
                RULES_VERSION,
                json.dumps({"complete": True}),
            ),
        )
        conn.executemany(
            "INSERT INTO travel (from_id, hospital_id, seconds, metres, run_id) "
            "VALUES (?, ?, ?, ?, ?)",
            [(*row, write_run_id) for row in travel_rows],
        )
        conn.executemany(
            "INSERT INTO hospital_travel (from_hospital, to_hospital, seconds, "
            "metres, run_id) VALUES (?, ?, ?, ?, ?)",
            [(*row, write_run_id) for row in h2h_rows],
        )
    write_seconds = time.perf_counter() - write_started

    query_plans = {
        "travel_by_run": _query_plan(conn, read_select_sql, (BENCH_RUN_ID,)),
        "hospital_travel_by_run": _query_plan(
            conn,
            "SELECT from_hospital, to_hospital, seconds, metres "
            "FROM hospital_travel WHERE run_id = ?",
            (BENCH_RUN_ID,),
        ),
        "gap_result_lookup": _query_plan(
            conn,
            "SELECT * FROM gap_result WHERE run_id = ? AND category = ? AND period = ?",
            (BENCH_RUN_ID, "red", "day"),
        ),
        "hospital_gate": _query_plan(
            conn,
            "SELECT h.id, h.coords_checked, h.source_id, s.name, "
            "(SELECT MIN(d.level) FROM designation d WHERE d.hospital_id = h.id) "
            "FROM hospital h LEFT JOIN source s ON s.id = h.source_id WHERE h.id = ?",
            ("H001",),
        ),
    }

    pack_started = time.perf_counter()
    built = build(
        corridor_id="corridor-x",
        conn=conn,
        run_id=BENCH_RUN_ID,
        version=PACK_VERSION,
        output_dir=root / "packs",
        built_at=BUILT_AT,
    )
    pack_seconds = time.perf_counter() - pack_started
    raw = pathlib.Path(built["pack_path"]).read_bytes()
    pack = built["pack"]
    pack_sha256 = hashlib.sha256(raw).hexdigest()
    if pack_sha256 != built["sha256"]:
        raise AssertionError("pack digest mismatch during benchmark")

    # Decision latency using the actual generated pack, cycling over both
    # directions and all categories/periods without exceptions.
    points = pack["points"]
    selections: list[tuple[str, str, dict[str, Any]]] = [
        (colour, period, point)
        for point in points
        for colour in ("red", "yellow", "green")
        for period in ("day", "night")
    ]
    decision_samples_ms: list[float] = []
    digest_results: list[Any] = []
    for index in range(max(1, selection_iterations)):
        colour, period, point = selections[index % len(selections)]
        started_ns = time.perf_counter_ns()
        result = select(colour, point, pack, [], NOW, period)
        elapsed_ms = (time.perf_counter_ns() - started_ns) / 1_000_000.0
        decision_samples_ms.append(elapsed_ms)
        if index < len(selections):
            digest_results.append(result)
    selection_digest = hashlib.sha256(
        json.dumps(digest_results, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    gap_digest_source = {
        name: collection["summary"] for name, collection in sorted(all_gaps.items())
    }
    gap_summary_digest = hashlib.sha256(
        json.dumps(gap_digest_source, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()

    report: dict[str, Any] = {
        "generated_at_utc": datetime.now(UTC).replace(microsecond=0).isoformat().replace(
            "+00:00", "Z"
        ),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "sqlite": sqlite3.sqlite_version,
        },
        "synthetic": {
            "corridor_km": corridor_km,
            "points_per_dir": points_per_dir,
            "demand_points": len(points),
            "hospitals": hospitals,
            "data_kind": "synthetic benchmark data (not real corridor/M1 data)",
            "times_kind": "modelled synthetic transport (not measured road times)",
        },
        "routing": {
            "total_seconds": round(routing_seconds, 6),
            "synthetic_transport_seconds": round(transport.request_seconds, 6),
            "top_level_matrix_calls": 2,
            "osrm_http_requests": transport.calls,
            "request_stats": transport.request_stats,
            "max_locations_per_request": max(
                stat["coordinates"] for stat in transport.request_stats
            ),
            "max_locations_limit": OSRM_MAX_LOCATIONS,
            "matrix_cells": transport.matrix_cells,
            "travel_rows": routed["travel_rows"],
            "hospital_travel_rows": routed["hospital_travel_rows"],
            "unreachable_travel": len(routed["unreachable_travel"]),
            "unreachable_hospital_travel": len(routed["unreachable_hospital_travel"]),
        },
        "database": {
            "travel_rows_read": len(travel_rows),
            "hospital_travel_rows_read": len(h2h_rows),
            "read_travel_median_ms": round(
                statistics.median(read_select_times) * 1000.0, 4
            ),
            "write_probe_rows": len(travel_rows) + len(h2h_rows) + 1,
            "write_probe_seconds": round(write_seconds, 6),
            "query_plans": query_plans,
        },
        "gaps": {
            "red_day_write_seconds": round(gap_red_day_seconds, 6),
            "red_day_read_median_ms": round(
                statistics.median(read_only_times) * 1000.0, 4
            ),
            "all_six_seconds": round(all_gaps_seconds, 6),
            "red_day_summary": red_day["summary"],
            "summary_digest": gap_summary_digest,
        },
        "pack": {
            "build_seconds": round(pack_seconds, 6),
            "raw_bytes": built["size_bytes"],
            "compressed_bytes": built["compressed_size_bytes"],
            "compression_ratio": round(
                built["compressed_size_bytes"] / built["size_bytes"], 4
            ),
            "raw_under_500kb": built["size_bytes"] < 500_000,
            "compressed_under_500kb": built["compressed_size_bytes"] < 500_000,
            "candidate_pruning_differences": built["pruning"]["difference_count"],
            "sha256": pack_sha256,
        },
        "selection": {
            "iterations": len(decision_samples_ms),
            "median_ms": round(statistics.median(decision_samples_ms), 4),
            "p95_ms": round(_percentile(decision_samples_ms, 0.95), 4),
            "max_ms": round(max(decision_samples_ms), 4),
            "target_under_100ms": _percentile(decision_samples_ms, 0.5) < 100.0
            and _percentile(decision_samples_ms, 0.95) < 100.0,
            "result_digest": selection_digest,
        },
        "limitations": [
            "Synthetic 100 km straight corridor with synthetic hospitals; not M1 data.",
            "Offline deterministic OSRM transport; not live OSRM or real road timings.",
            "Desktop host runtime; low-cost Android phone benchmark requires M4.",
            "Decision latency measured in Python; TypeScript host timing is separate.",
        ],
    }
    conn.close()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--corridor-km", type=float, default=DEFAULT_CORRIDOR_KM)
    parser.add_argument("--points-per-dir", type=int, default=DEFAULT_POINTS_PER_DIR)
    parser.add_argument("--hospitals", type=int, default=DEFAULT_HOSPITALS)
    parser.add_argument("--selection-iterations", type=int, default=1200)
    parser.add_argument("--query-repetitions", type=int, default=5)
    parser.add_argument("--pretty", action="store_true")
    args = parser.parse_args(argv)
    report = run_benchmark(
        args.workspace,
        corridor_km=args.corridor_km,
        points_per_dir=args.points_per_dir,
        hospitals=args.hospitals,
        selection_iterations=args.selection_iterations,
        query_repetitions=args.query_repetitions,
    )
    print(
        json.dumps(
            report,
            indent=2 if args.pretty else None,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry
    raise SystemExit(main())
