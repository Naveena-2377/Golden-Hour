"""Observability, privacy-safety and failure-policy tests (Task 16)."""

from __future__ import annotations

import json
import sqlite3
import urllib.error
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest

from pipeline import cli
from pipeline._common import DataError, PackVersionError, RoutingError
from pipeline.gap import compute_all_gaps, compute_gaps
from pipeline.observability import (
    ObservabilityError,
    append_event,
    build_event,
    classify_error,
    configured_log_path,
    error_validation_count,
    sanitise_value,
)
from pipeline.pack import build, publish, rollback
from pipeline.routing import OSRMTableClient, run_routing
from tests.python._db_helpers import build_sample_db
from tests.python.test_cli import _fresh_db, _install_transport

SAMPLE_RUN = "2026-12-16T09-30Z-sample"
NOW = "2026-12-16T10:00:00Z"
EXPECTED_STATS = {
    "batches_total": 2,
    "batches_succeeded": 2,
    "batches_failed": 0,
    "http_request_attempts": 2,
    "retries": 0,
    "cells_requested": 24,
    "cells_unreachable": 1,
}


def _invoke(capsys: pytest.CaptureFixture[str], argv: list[str]) -> tuple[int, str, str]:
    code = cli.main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _read_events(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


_FORBIDDEN_EXACT_TEST_KEYS = {
    "raw",
    "raw_gps",
    "raw_location",
    "env",
    "environ",
    "user_name",
    "point",
    "points",
    "geojson",
    "geometry",
    "features",
    "request",
}


def _assert_no_sensitive_keys(value: Any) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = key.lower()
            assert normalized not in _FORBIDDEN_EXACT_TEST_KEYS, key
            for token in (
                "lat",
                "lon",
                "lng",
                "coord",
                "gps",
                "phone",
                "email",
                "token",
                "password",
                "secret",
                "authorization",
            ):
                assert token not in normalized, (key, token)
            _assert_no_sensitive_keys(item)
    elif isinstance(value, list):
        for item in value:
            _assert_no_sensitive_keys(item)


def _table_response(url: str) -> dict[str, Any]:
    parsed = urlsplit(url)
    coord_text = parsed.path.rsplit("/driving/", 1)[-1]
    coords = [
        tuple(float(part) for part in item.split(","))
        for item in coord_text.split(";")
    ]
    return {
        "code": "Ok",
        "durations": [[100.0]],
        "distances": [[200.0]],
        "sources": [{"location": list(coords[0]), "distance": 0.0}],
        "destinations": [{"location": list(coords[1]), "distance": 0.0}],
    }


def test_sanitiser_drops_coordinates_pii_secrets_and_redacts_text():
    raw = {
        "corridor_id": "corridor-x",
        "demand_points": 12,
        "engine_version": "osrm-test-6.0",
        "rules_version": "0.1-demo",
        "feature_count": 3,
        "patient_lat": 12.9,
        "lon": 80.1,
        "raw_gps": "80.1,12.9",
        "phone": "+910000000001",
        "email": "person@example.com",
        "hospital_name": "Secret Hospital",
        "authorization": "Bearer abc.def.ghi",
        "password": "hunter2",
        "token": "t0ken",
        "points": [[80.1, 12.9]],
        "geojson": {"type": "FeatureCollection", "features": []},
        "note": (
            "postgres://user:pass@db.example/x "
            "Authorization: Bearer abc.def.ghi "
            "password=hunter2 "
            "sk_live_1234567890ABCDEF "
            "/table/v1/driving/80.123456,12.987654?annotations=duration,distance "
            r"C:\Users\Alice\secret "
            "JWT eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdef1234567890"
        ),
    }
    clean = sanitise_value(raw)
    assert clean["corridor_id"] == "corridor-x"
    assert clean["demand_points"] == 12
    assert clean["engine_version"] == "osrm-test-6.0"
    assert clean["rules_version"] == "0.1-demo"
    assert clean["feature_count"] == 3
    for forbidden in (
        "patient_lat",
        "lon",
        "raw_gps",
        "phone",
        "email",
        "hospital_name",
        "authorization",
        "password",
        "token",
        "points",
        "geojson",
    ):
        assert forbidden not in clean
    note = clean["note"]
    for leaked in (
        "user:pass",
        "abc.def.ghi",
        "hunter2",
        "sk_live_",
        "80.123456",
        "Alice",
        "eyJhbGci",
    ):
        assert leaked not in note
    assert "[REDACTED]@db.example/x" in note
    assert "[REDACTED_COORDS]" in note
    assert "[USERPROFILE]" in note
    assert "[REDACTED_JWT]" in note
    assert "[REDACTED_KEY]" in note
    assert "\n" not in note


def test_build_event_distinguishes_warnings_from_fatal_failures():
    ok = build_event(
        "route",
        status="ok",
        duration_ms=12.3456,
        details={"run_id": "run-1", "user_phone": "+91", "lat": 12.0},
        warnings=["1 pair unreachable"],
        timestamp=NOW,
    )
    assert ok["schema_version"] == 1
    assert ok["timestamp"] == NOW
    assert ok["stage"] == "route"
    assert ok["status"] == "ok"
    assert ok["duration_ms"] == 12.346
    assert ok["validation_failures"] == 0
    assert ok["warnings"] == ["1 pair unreachable"]
    assert ok["details"] == {"run_id": "run-1"}
    assert "fatal" not in ok

    failed = build_event(
        "route",
        status="failed",
        duration_ms=-5,
        error=DataError("bad input"),
        timestamp=NOW,
    )
    assert failed["duration_ms"] == 0.0
    assert failed["validation_failures"] == 1
    assert failed["fatal"] == {
        "type": "DataError",
        "category": "validation",
        "message": "bad input",
    }
    version_error = build_event(
        "pack",
        status="failed",
        duration_ms=1,
        error=PackVersionError("already exists"),
        timestamp=NOW,
    )
    assert version_error["fatal"]["category"] == "version_conflict"
    assert version_error["validation_failures"] == 1
    network_error = build_event(
        "route",
        status="failed",
        duration_ms=1,
        error=RoutingError("OSRM request failed after retries"),
        timestamp=NOW,
    )
    assert network_error["fatal"]["category"] == "routing"
    assert network_error["validation_failures"] == 0

    assert classify_error(DataError("x")) == "validation"
    assert classify_error(PackVersionError("x")) == "version_conflict"
    assert classify_error(sqlite3.OperationalError("x")) == "database"
    assert classify_error(OSError("x")) == "io"
    assert error_validation_count(DataError("x")) == 1
    assert error_validation_count(RoutingError("network")) == 0

    with pytest.raises(ObservabilityError, match="status"):
        build_event("route", status="maybe", duration_ms=1)
    with pytest.raises(ObservabilityError, match="timestamp"):
        build_event("route", status="ok", duration_ms=1, timestamp="not-a-time")


def test_append_event_writes_sanitised_jsonl_and_configured_log_path(tmp_path, monkeypatch):
    monkeypatch.delenv("PIPELINE_LOG_FILE", raising=False)
    log_path = tmp_path / "nested" / "events.jsonl"
    event = build_event(
        "pack",
        status="ok",
        duration_ms=1.0,
        details={"version": "2026.12.1", "token": "secret-token"},
        timestamp=NOW,
    )
    append_event(log_path, event)
    append_event(log_path, {**event, "stage": "gaps"})
    events = _read_events(log_path)
    assert [item["stage"] for item in events] == ["pack", "gaps"]
    assert "token" not in events[0]["details"]
    assert log_path.read_text(encoding="utf-8").count("\n") == 2

    explicit = tmp_path / "explicit.jsonl"
    assert configured_log_path(str(explicit)) == explicit
    assert configured_log_path() is None
    monkeypatch.setenv("PIPELINE_LOG_FILE", "   ")
    assert configured_log_path() is None
    monkeypatch.setenv("PIPELINE_LOG_FILE", str(explicit))
    assert configured_log_path() == explicit
    assert configured_log_path(str(log_path)) == log_path
    with pytest.raises(ObservabilityError, match="non-empty"):
        configured_log_path("   ")
    with pytest.raises(ObservabilityError, match="cannot append"):
        append_event(tmp_path, event)


def test_osrm_client_request_stats_and_routing_run_observability(tmp_path, monkeypatch):
    attempts = {"count": 0}

    def flaky_transport(url: str, timeout: float) -> dict[str, Any]:
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise TimeoutError("temporary timeout")
        return _table_response(url)

    client = OSRMTableClient(
        "http://osrm.test",
        timeout=1,
        max_retries=2,
        retry_backoff_s=0,
        transport=flaky_transport,
    )
    matrix = client.matrix(
        [{"lon": 80.0, "lat": 12.0}],
        [{"lon": 80.1, "lat": 12.1}],
    )
    assert matrix == [[(100.0, 200.0)]]
    assert client.stats() == {
        "batches_total": 1,
        "batches_succeeded": 1,
        "batches_failed": 0,
        "http_request_attempts": 3,
        "retries": 2,
        "cells_requested": 1,
        "cells_unreachable": 0,
    }

    failing_client = OSRMTableClient(
        "http://osrm.test",
        max_retries=1,
        retry_backoff_s=0,
        transport=lambda url, timeout: (_ for _ in ()).throw(
            urllib.error.URLError("down")
        ),
    )
    with pytest.raises(RoutingError, match="after retries"):
        failing_client.matrix(
            [{"lon": 80.0, "lat": 12.0}],
            [{"lon": 80.1, "lat": 12.1}],
        )
    assert failing_client.stats() == {
        "batches_total": 1,
        "batches_succeeded": 0,
        "batches_failed": 1,
        "http_request_attempts": 2,
        "retries": 1,
        "cells_requested": 1,
        "cells_unreachable": 0,
    }

    database = _fresh_db(tmp_path, "sample.db")
    speeds_path = tmp_path / "speeds.yaml"
    speeds_path.write_text(
        "day: 1.2\nnight: 1.5\nnight_from: '20:00'\nnight_to: '06:00'\n"
        "stabilise_scenarios_min: [30, 120]\nhandover_min: 0\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("OSRM_VERSION", raising=False)
    state = _install_transport(monkeypatch)
    result = run_routing(
        str(database),
        "corridor-x",
        run_id="obs-run-1",
        speeds_path=speeds_path,
        osm_date="2026-12-01",
        engine_version="osrm-test-6.0",
    )
    assert result["run_id"] == "obs-run-1"
    assert result["engine_version"] == "osrm-test-6.0"
    assert result["duration_ms"] >= 0
    assert result["validation_failures"] == 0
    assert result["request_stats"] == EXPECTED_STATS
    assert result["warnings"] == [
        "1 travel pair(s) unreachable and omitted from tables"
    ]
    assert state["clients"][-1].stats() == EXPECTED_STATS

    conn = sqlite3.connect(database)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT notes FROM run WHERE id = 'obs-run-1'"
        ).fetchone()
    finally:
        conn.close()
    notes = json.loads(row["notes"])
    assert notes["complete"] is True
    assert notes["engine"] == "osrm"
    assert notes["engine_version"] == "osrm-test-6.0"
    assert notes["profile"] == "driving"
    assert notes["osm_date"] == "2026-12-01"
    assert notes["duration_ms"] >= 0
    assert notes["validation_failures"] == 0
    assert notes["request_stats"] == EXPECTED_STATS
    assert notes["warnings"] == [
        "1 travel pair(s) unreachable and omitted from tables"
    ]
    _assert_no_sensitive_keys(notes)

    with pytest.raises(RoutingError, match="engine_version"):
        run_routing(
            str(database),
            "corridor-x",
            run_id="bad-version",
            engine_version="   ",
            speeds_path=speeds_path,
        )
    check = sqlite3.connect(database)
    try:
        bad_count = check.execute(
            "SELECT COUNT(*) FROM run WHERE id = 'bad-version'"
        ).fetchone()[0]
    finally:
        check.close()
    assert bad_count == 0


def test_gap_and_pack_reports_add_observability_without_changing_contracts(tmp_path):
    database = tmp_path / "reports.db"
    conn = build_sample_db(database)
    try:
        gap_report: dict[str, Any] = {}
        collection = compute_gaps(
            "red",
            "day",
            conn,
            corridor_id="corridor-x",
            run_id=SAMPLE_RUN,
            write_db=False,
            write_file=False,
            pack_version="2026.12.1",
            report=gap_report,
        )
        assert set(collection) == {"type", "summary", "meta", "features"}
        assert gap_report["run_id"] == SAMPLE_RUN
        assert gap_report["corridor_id"] == "corridor-x"
        assert gap_report["category"] == "red"
        assert gap_report["period"] == "day"
        assert gap_report["rules_version"] == "0.1-demo"
        assert gap_report["pack_version"] == "2026.12.1"
        assert gap_report["osm_date"] == "2026-12-01"
        assert gap_report["synthetic"] is True
        assert gap_report["feature_count"] == len(collection["features"])
        assert (
            gap_report["gap_feature_count"]
            + gap_report["unknown_gap_feature_count"]
            == gap_report["feature_count"]
        )
        assert gap_report["db_rows_written"] == 0
        assert gap_report["geojson_written"] is False
        assert gap_report["validation_failures"] == 0
        assert gap_report["duration_ms"] >= 0
        assert any("placeholder" in warning for warning in gap_report["warnings"])
        _assert_no_sensitive_keys(gap_report)

        all_report: dict[str, Any] = {}
        results = compute_all_gaps(
            "corridor-x",
            conn=conn,
            run_id=SAMPLE_RUN,
            categories=("red",),
            periods=("day", "night"),
            write_db=False,
            write_file=False,
            pack_version="2026.12.1",
            report=all_report,
        )
        assert list(results) == ["red_day", "red_night"]
        assert all_report["combination_count"] == 2
        assert all_report["run_id"] == SAMPLE_RUN
        assert all_report["rules_version"] == "0.1-demo"
        assert all_report["pack_version"] == "2026.12.1"
        assert all_report["osm_date"] == "2026-12-01"
        assert all_report["feature_count"] == sum(
            len(item["features"]) for item in results.values()
        )
        assert all_report["validation_failures"] == 0
        assert all_report["duration_ms"] >= 0
        assert list(all_report["combinations"]) == ["red_day", "red_night"]
        placeholder_warnings = [
            warning for warning in all_report["warnings"] if "placeholder" in warning
        ]
        assert len(placeholder_warnings) == 1
        _assert_no_sensitive_keys(all_report)

        pack_root = tmp_path / "packs"
        build_report: dict[str, Any] = {}
        first = build(
            "corridor-x",
            conn=conn,
            run_id=SAMPLE_RUN,
            version="2026.12.5",
            output_dir=pack_root,
            built_at="2026-12-16T09:00:00Z",
            report=build_report,
        )
        assert build_report["version"] == first["version"] == "2026.12.5"
        assert build_report["run_id"] == SAMPLE_RUN
        assert build_report["corridor_id"] == "corridor-x"
        assert build_report["rules_version"] == "0.1-demo"
        assert build_report["osm_date"] == "2026-12-01"
        assert build_report["demo"] is True
        assert build_report["synthetic"] is True
        assert build_report["sha256"] == first["sha256"]
        assert build_report["size_bytes"] == first["size_bytes"]
        assert build_report["size_bytes"] == len(Path(first["pack_path"]).read_bytes())
        assert build_report["compressed_size_bytes"] == first["compressed_size_bytes"]
        assert (
            build_report["pruning_difference_count"]
            == first["pruning"]["difference_count"]
        )
        assert build_report["validation_failures"] == 0
        assert build_report["duration_ms"] >= 0
        assert any("unapproved rules" in item for item in build_report["warnings"])
        assert any("placeholder" in item for item in build_report["warnings"])
        _assert_no_sensitive_keys(build_report)

        publish_report: dict[str, Any] = {}
        manifest = publish(
            "corridor-x",
            "2026.12.5",
            conn=conn,
            output_dir=pack_root,
            now=NOW,
            report=publish_report,
        )
        assert publish_report["version"] == manifest["version"] == "2026.12.5"
        assert publish_report["sha256"] == manifest["sha256"]
        assert publish_report["size_bytes"] == manifest["size_bytes"]
        assert publish_report["validation_failures"] == 0
        assert publish_report["duration_ms"] >= 0
        assert any("demo pack published" in item for item in publish_report["warnings"])
        _assert_no_sensitive_keys(publish_report)

        second = build(
            "corridor-x",
            conn=conn,
            run_id=SAMPLE_RUN,
            built_at="2026-12-16T10:00:00Z",
            output_dir=pack_root,
        )
        publish(
            "corridor-x",
            second["version"],
            conn=conn,
            output_dir=pack_root,
            now=NOW,
        )
        rollback_report: dict[str, Any] = {}
        restored = rollback(
            "corridor-x",
            "2026.12.5",
            conn=conn,
            output_dir=pack_root,
            now=NOW,
            report=rollback_report,
        )
        assert restored["version"] == "2026.12.5"
        assert rollback_report["version"] == "2026.12.5"
        assert rollback_report["validation_failures"] == 0
        assert rollback_report["duration_ms"] >= 0
        assert rollback_report["warnings"] == []
        _assert_no_sensitive_keys(rollback_report)
    finally:
        conn.close()


def test_cli_route_logs_safe_success_event_and_preserves_output(
    tmp_path, capsys, monkeypatch
):
    database = _fresh_db(tmp_path, "cli.db")
    monkeypatch.delenv("PIPELINE_LOG_FILE", raising=False)
    state = _install_transport(monkeypatch)
    log_path = tmp_path / "logs" / "route.jsonl"
    code, out, err = _invoke(
        capsys,
        [
            "route",
            "--db",
            str(database),
            "--corridor",
            "corridor-x",
            "--run-id",
            "cli-obs-route",
            "--osm-date",
            "2026-12-01",
            "--engine-version",
            "osrm-test-6.0",
            "--log-file",
            str(log_path),
        ],
    )
    assert code == 0, err
    assert err == ""
    assert out == (
        "route: stored run cli-obs-route for corridor-x "
        "(2 points x 4 hospitals, 7 travel rows, 12 h2h rows; 1 unreachable)\n"
    )
    events = _read_events(log_path)
    assert len(events) == 1
    event = events[0]
    assert event["schema_version"] == 1
    assert event["stage"] == "route"
    assert event["status"] == "ok"
    assert event["validation_failures"] == 0
    assert event["warnings"] == [
        "1 travel pair(s) unreachable and omitted from tables"
    ]
    assert "fatal" not in event
    assert event["timestamp"].endswith("Z")
    assert event["duration_ms"] >= 0
    details = event["details"]
    assert details["run_id"] == "cli-obs-route"
    assert details["corridor_id"] == "corridor-x"
    assert details["engine_version"] == "osrm-test-6.0"
    assert details["rules_version"] == "0.1-demo"
    assert details["osm_date"] == "2026-12-01"
    assert details["demand_points"] == 2
    assert details["hospitals"] == 4
    assert details["travel_rows"] == 7
    assert details["hospital_travel_rows"] == 12
    assert details["unreachable_travel_count"] == 1
    assert details["unreachable_hospital_travel_count"] == 0
    assert details["validation_failures"] == 0
    assert details["request_stats"] == state["clients"][-1].stats()
    _assert_no_sensitive_keys(event)
    raw = log_path.read_text(encoding="utf-8")
    assert "http://" not in raw
    assert '"lat"' not in raw and '"lon"' not in raw
    assert '"coordinates"' not in raw


def test_cli_gaps_logs_event_via_env_log_file(tmp_path, capsys, monkeypatch):
    database = _fresh_db(tmp_path, "gaps.db")
    monkeypatch.delenv("VITE_CORRIDOR_ID", raising=False)
    log_path = tmp_path / "gaps.jsonl"
    monkeypatch.setenv("PIPELINE_LOG_FILE", str(log_path))
    output_dir = tmp_path / "gaps"
    code, out, err = _invoke(
        capsys,
        [
            "gaps",
            "--db",
            str(database),
            "--corridor",
            "corridor-x",
            "--pack-version",
            "2026.12.1",
            "--category",
            "red",
            "--period",
            "day",
            "--output-dir",
            str(output_dir),
        ],
    )
    assert code == 0, err
    assert err == ""
    assert out == (
        "gaps: red_day median=26.0 worst=35.0 km_with_gap=2.0/2.0 "
        "over10=2.0 over20=1.0 over30=1.0\n"
    )
    events = _read_events(log_path)
    assert len(events) == 1
    event = events[0]
    assert event["stage"] == "gaps"
    assert event["status"] == "ok"
    assert event["validation_failures"] == 0
    assert any("placeholder" in warning for warning in event["warnings"])
    details = event["details"]
    assert details["run_id"] == SAMPLE_RUN
    assert details["corridor_id"] == "corridor-x"
    assert details["rules_version"] == "0.1-demo"
    assert details["pack_version"] == "2026.12.1"
    assert details["osm_date"] == "2026-12-01"
    assert details["combination_count"] == 1
    assert details["feature_count"] > 0
    assert details["db_rows_written"] == 2
    assert details["geojson_files_written"] == 1
    assert details["combinations"]["red_day"]["category"] == "red"
    assert details["combinations"]["red_day"]["period"] == "day"
    _assert_no_sensitive_keys(event)


def test_cli_validation_failure_is_structured_and_not_silent(
    tmp_path, capsys, monkeypatch
):
    database = _fresh_db(tmp_path, "failure.db")
    monkeypatch.delenv("PIPELINE_LOG_FILE", raising=False)
    state = _install_transport(monkeypatch)
    log_path = tmp_path / "failed.jsonl"
    code, out, err = _invoke(
        capsys,
        [
            "route",
            "--db",
            str(database),
            "--corridor",
            "corridor-x",
            "--run-id",
            "bad-date-log",
            "--osm-date",
            "not-a-date",
            "--log-file",
            str(log_path),
        ],
    )
    assert code == 1
    assert out == ""
    assert "invalid osm_date" in err
    assert "Traceback" not in err
    assert state["urls"] == []
    events = _read_events(log_path)
    assert len(events) == 1
    event = events[0]
    assert event["status"] == "failed"
    assert event["validation_failures"] == 1
    assert event["fatal"]["type"] == "RoutingValidationError"
    assert event["fatal"]["category"] == "validation"
    assert "invalid osm_date" in event["fatal"]["message"]
    assert event["details"]["corridor_id"] == "corridor-x"
    assert event["details"]["requested_run_id"] == "bad-date-log"
    conn = sqlite3.connect(database)
    try:
        count = conn.execute(
            "SELECT COUNT(*) FROM run WHERE id = 'bad-date-log'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert count == 0


def test_cli_corrupted_pack_rejected_and_previous_release_retained(
    tmp_path, capsys, monkeypatch
):
    database_path = tmp_path / "packs.db"
    conn = build_sample_db(database_path)
    conn.close()
    pack_root = tmp_path / "packs"
    first = build(
        "corridor-x",
        conn=str(database_path),
        run_id=SAMPLE_RUN,
        version="2026.12.1",
        output_dir=pack_root,
        built_at="2026-12-16T09:00:00Z",
    )
    second = build(
        "corridor-x",
        conn=str(database_path),
        run_id=SAMPLE_RUN,
        version="2026.12.2",
        output_dir=pack_root,
        built_at="2026-12-16T10:00:00Z",
    )
    manifest_path = Path(first["manifest_path"])
    manifest_before = manifest_path.read_bytes()
    corrupted_path = Path(second["pack_path"])
    corrupted_path.write_bytes(corrupted_path.read_bytes() + b"corrupt")

    monkeypatch.delenv("PIPELINE_LOG_FILE", raising=False)
    log_path = tmp_path / "corrupt.jsonl"
    code, out, err = _invoke(
        capsys,
        [
            "pack",
            "--db",
            str(database_path),
            "--corridor",
            "corridor-x",
            "--output-dir",
            str(pack_root),
            "--rollback",
            "2026.12.2",
            "--log-file",
            str(log_path),
        ],
    )
    assert code == 1
    assert out == ""
    assert "Traceback" not in err
    assert manifest_path.read_bytes() == manifest_before
    events = _read_events(log_path)
    assert len(events) == 1
    event = events[0]
    assert event["stage"] == "pack"
    assert event["status"] == "failed"
    assert event["validation_failures"] == 1
    assert event["fatal"]["category"] == "validation"
    assert "\n" not in event["fatal"]["message"]
    assert event["details"]["corridor_id"] == "corridor-x"
    assert event["details"]["rollback_to"] == "2026.12.2"
    conn = sqlite3.connect(database_path)
    try:
        current = conn.execute(
            "SELECT version FROM pack_release WHERE corridor_id = 'corridor-x' "
            "AND is_current = 1"
        ).fetchone()[0]
    finally:
        conn.close()
    assert current == "2026.12.1"


def test_cli_pack_build_and_whatif_log_safe_success_events(
    tmp_path, capsys, monkeypatch
):
    database_path = tmp_path / "cli-pack.db"
    conn = build_sample_db(database_path)
    conn.close()
    monkeypatch.delenv("PIPELINE_LOG_FILE", raising=False)
    pack_root = tmp_path / "packs"
    log_path = tmp_path / "pack.jsonl"
    code, out, err = _invoke(
        capsys,
        [
            "pack",
            "--db",
            str(database_path),
            "--corridor",
            "corridor-x",
            "--run-id",
            SAMPLE_RUN,
            "--version",
            "2026.12.9",
            "--output-dir",
            str(pack_root),
            "--log-file",
            str(log_path),
        ],
    )
    assert code == 0, err
    assert err == ""
    assert "pack: built corridor-x 2026.12.9" in out
    event = _read_events(log_path)[0]
    assert event["stage"] == "pack"
    assert event["status"] == "ok"
    assert event["validation_failures"] == 0
    details = event["details"]
    assert details["version"] == "2026.12.9"
    assert details["run_id"] == SAMPLE_RUN
    assert details["corridor_id"] == "corridor-x"
    assert details["rules_version"] == "0.1-demo"
    assert details["osm_date"] == "2026-12-01"
    assert details["validation_failures"] == 0
    assert details["size_bytes"] > 0
    assert details["compressed_size_bytes"] > 0
    assert details["sha256"]
    assert any("unapproved rules" in item for item in event["warnings"])
    _assert_no_sensitive_keys(event)

    # Real what-if needs an existing current pack to resolve metadata.
    monkeypatch.setenv("PIPELINE_LOG_FILE", str(tmp_path / "whatif.jsonl"))
    request = {
        "corridor": "corridor-x",
        "category": "red",
        "period": "day",
        "changes": [{"hospital_id": "H004", "set_level": 1}],
        "include_geojson": False,
    }
    code, out, err = _invoke(
        capsys,
        ["whatif", "--db", str(database_path), "--request", json.dumps(request)],
    )
    assert code == 0, err
    assert err == ""
    response = json.loads(out)
    assert set(response) == {"base", "scenario", "delta", "geojson"}
    assert response["geojson"] is None
    whatif_event = _read_events(tmp_path / "whatif.jsonl")[0]
    assert whatif_event["stage"] == "whatif"
    assert whatif_event["status"] == "ok"
    assert whatif_event["validation_failures"] == 0
    wdetails = whatif_event["details"]
    assert wdetails["corridor_id"] == "corridor-x"
    assert wdetails["category"] == "red"
    assert wdetails["period"] == "day"
    assert wdetails["change_count"] == 1
    assert wdetails["base"] == response["base"]
    assert wdetails["scenario"] == response["scenario"]
    assert wdetails["delta"] == response["delta"]
    _assert_no_sensitive_keys(whatif_event)


def test_cli_rejects_empty_log_file_before_running_command(tmp_path, capsys, monkeypatch):
    database = _fresh_db(tmp_path, "emptylog.db")
    monkeypatch.delenv("PIPELINE_LOG_FILE", raising=False)
    state = _install_transport(monkeypatch)
    code, out, err = _invoke(
        capsys,
        [
            "route",
            "--db",
            str(database),
            "--corridor",
            "corridor-x",
            "--run-id",
            "never-run",
            "--log-file",
            "",
        ],
    )
    assert code == 1
    assert out == ""
    assert "--log-file must be a non-empty path" in err
    assert "Traceback" not in err
    assert state["urls"] == []
    conn = sqlite3.connect(database)
    try:
        count = conn.execute(
            "SELECT COUNT(*) FROM run WHERE id = 'never-run'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert count == 0
