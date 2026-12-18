"""Synthetic M2->M3 integration handoff checks (Task 19, M2 side)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from pipeline._common import PackError, PackValidationError
from pipeline.gap import compute_gaps, stretches
from pipeline.pack import build, publish, rollback, validate
from pipeline.whatif import run_whatif
from tests.python._db_helpers import build_sample_db

RUN_ID = "2026-12-16T09-30Z-sample"
TRACKED_TABLES = (
    "run",
    "travel",
    "hospital_travel",
    "gap_result",
    "pack_release",
    "hospital",
    "designation",
)


def _snapshot(conn) -> dict[str, list[tuple]]:
    return {
        table: [
            tuple(row)
            for row in conn.execute(f"SELECT * FROM {table}").fetchall()
        ]
        for table in TRACKED_TABLES
    }


def test_m2_artifacts_link_versions_hashes_and_whatif_is_read_only(tmp_path):
    conn = build_sample_db(tmp_path / "m3-handoff.db")
    gaps_dir = tmp_path / "gaps"
    gap_report: dict = {}
    collection = compute_gaps(
        "red",
        "day",
        conn,
        corridor_id="corridor-x",
        run_id=RUN_ID,
        pack_version="2026.12.1",
        output_dir=gaps_dir,
        write_db=True,
        write_file=True,
        report=gap_report,
    )

    geojson_path = gaps_dir / "corridor-x" / "red_day.geojson"
    assert geojson_path.exists()
    assert json.loads(geojson_path.read_text(encoding="utf-8")) == collection
    assert collection["meta"]["run_id"] == RUN_ID
    assert collection["meta"]["pack_version"] == "2026.12.1"
    assert collection["meta"]["rules_version"] == "0.1-demo"
    assert collection["meta"]["osm_date"] == "2026-12-01"
    assert collection["meta"]["synthetic"] is True
    assert gap_report["validation_failures"] == 0

    gap_rows = conn.execute(
        "SELECT * FROM gap_result WHERE run_id = ? AND category = 'red' "
        "AND period = 'day' ORDER BY demand_point_id",
        (RUN_ID,),
    ).fetchall()
    assert len(gap_rows) == len(collection["features"]) == 2
    assert all(row["run_id"] == RUN_ID for row in gap_rows)
    assert all(
        row["run_id"] == RUN_ID
        for row in conn.execute("SELECT run_id FROM travel").fetchall()
    )
    assert all(
        row["run_id"] == RUN_ID
        for row in conn.execute("SELECT run_id FROM hospital_travel").fetchall()
    )

    # M3's /gaps/stretches consumes this function and direction-aware stretches.
    assert stretches(collection, 20.0) == [
        {
            "dir": "F",
            "km_from": 80.0,
            "km_to": 81.0,
            "length_km": 1.0,
            "max_gap_min": 35.0,
            "mean_gap_min": 35.0,
        }
    ]

    pack_root = tmp_path / "packs"
    first = build(
        "corridor-x",
        conn=conn,
        run_id=RUN_ID,
        version="2026.12.1",
        output_dir=pack_root,
        built_at="2026-12-16T09:00:00Z",
    )
    first_raw = Path(first["pack_path"]).read_bytes()
    first_manifest = json.loads(
        Path(first["manifest_path"]).read_text(encoding="utf-8")
    )
    assert first_manifest == first["manifest"]
    assert first_manifest["sha256"] == hashlib.sha256(first_raw).hexdigest()
    assert first_manifest["size_bytes"] == len(first_raw)
    assert first_manifest["pack_url"] == "/v1/packs/corridor-x/2026.12.1"
    assert validate(first["pack_path"], first["manifest_path"], conn=conn) is True
    release = conn.execute(
        "SELECT * FROM pack_release WHERE corridor_id = 'corridor-x' "
        "AND version = '2026.12.1'"
    ).fetchone()
    assert release["run_id"] == RUN_ID
    assert release["rules_version"] == "0.1-demo"
    assert release["sha256"] == first_manifest["sha256"]
    assert release["size_bytes"] == first_manifest["size_bytes"]
    assert release["is_current"] == 1

    second = build(
        "corridor-x",
        conn=conn,
        run_id=RUN_ID,
        version="2026.12.2",
        output_dir=pack_root,
        built_at="2026-12-16T10:00:00Z",
    )
    published = publish(
        "corridor-x",
        "2026.12.2",
        conn=conn,
        output_dir=pack_root,
        now="2026-12-16T11:00:00Z",
    )
    assert published == second["manifest"]
    manifest_path = Path(first["manifest_path"])
    assert json.loads(manifest_path.read_text(encoding="utf-8")) == second["manifest"]
    assert conn.execute(
        "SELECT version FROM pack_release WHERE corridor_id = 'corridor-x' "
        "AND is_current = 1"
    ).fetchone()["version"] == "2026.12.2"

    restored = rollback(
        "corridor-x",
        "2026.12.1",
        conn=conn,
        output_dir=pack_root,
        now="2026-12-16T12:00:00Z",
    )
    assert restored == first["manifest"]
    assert json.loads(manifest_path.read_text(encoding="utf-8")) == first["manifest"]
    assert conn.execute(
        "SELECT version FROM pack_release WHERE corridor_id = 'corridor-x' "
        "AND is_current = 1"
    ).fetchone()["version"] == "2026.12.1"

    before = _snapshot(conn)
    response = run_whatif(
        {
            "corridor": "corridor-x",
            "category": "red",
            "period": "day",
            "changes": [{"hospital_id": "H002", "restore_capability": "ct"}],
            "include_geojson": True,
        },
        conn=conn,
        pack_version="2026.12.1",
    )
    assert set(response) == {"base", "scenario", "delta", "geojson"}
    assert response["geojson"]["type"] == "FeatureCollection"
    assert response["base"]["corridor"] == "corridor-x"
    assert response["scenario"]["corridor"] == "corridor-x"
    assert set(response["delta"]) >= {
        "km_improved",
        "median_gap_delta_min",
        "worst_gap_delta_min",
        "total_minutes_saved",
    }
    assert _snapshot(conn) == before
    conn.close()


def test_m3_serving_refusals_keep_previous_manifest_and_pointer(tmp_path):
    conn = build_sample_db(tmp_path / "m3-refusal.db")
    pack_root = tmp_path / "packs"
    first = build(
        "corridor-x",
        conn=conn,
        run_id=RUN_ID,
        version="2026.12.1",
        output_dir=pack_root,
        built_at="2026-12-16T09:00:00Z",
    )
    assert first["pack"]["demo"] is True

    conn.execute(
        "UPDATE rule_set SET status = 'approved', approved_by = 'Synthetic Reviewer', "
        "approved_on = '2026-12-16' WHERE version = '0.1-demo'"
    )
    conn.commit()
    second = build(
        "corridor-x",
        conn=conn,
        run_id=RUN_ID,
        version="2026.12.2",
        output_dir=pack_root,
        built_at="2026-12-16T10:00:00Z",
    )
    assert second["pack"]["demo"] is False

    # Draft rules cannot publish a non-demo release; earlier release stays current.
    conn.execute("UPDATE rule_set SET status = 'draft' WHERE version = '0.1-demo'")
    conn.commit()
    with pytest.raises(PackError, match="non-demo pack with draft rules"):
        publish(
            "corridor-x",
            "2026.12.2",
            conn=conn,
            output_dir=pack_root,
            now="2026-12-16T11:00:00Z",
        )
    assert conn.execute(
        "SELECT version FROM pack_release WHERE corridor_id = 'corridor-x' "
        "AND is_current = 1"
    ).fetchone()["version"] == "2026.12.1"
    manifest_path = Path(first["manifest_path"])
    assert json.loads(manifest_path.read_text(encoding="utf-8")) == first["manifest"]

    # Approve rules, corrupt the candidate artifact bytes, and confirm refusal
    # preserves the previous current release/manifest.
    conn.execute("UPDATE rule_set SET status = 'approved' WHERE version = '0.1-demo'")
    conn.commit()
    Path(second["pack_path"]).write_bytes(b'{"corrupted":true}\n')
    with pytest.raises(PackValidationError):
        publish(
            "corridor-x",
            "2026.12.2",
            conn=conn,
            output_dir=pack_root,
            now="2026-12-16T12:00:00Z",
        )
    assert conn.execute(
        "SELECT version FROM pack_release WHERE corridor_id = 'corridor-x' "
        "AND is_current = 1"
    ).fetchone()["version"] == "2026.12.1"
    assert json.loads(manifest_path.read_text(encoding="utf-8")) == first["manifest"]
    assert validate(first["pack_path"], first["manifest_path"], conn=conn) is True
    conn.close()
