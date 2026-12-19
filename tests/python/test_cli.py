"""Isolated tests for the pipeline CLI (Task 10).

Every test uses a temporary SQLite database, temporary output directories and
mocked OSRM transports.  Nothing writes to the repository's data/out tree.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from pipeline.cli import COMMANDS, USAGE, main
from pipeline.routing import OSRMTableClient
from tests.python._db_helpers import build_sample_db

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_RUN = "2026-12-16T09-30Z-sample"
GAP_FIXTURE = ROOT / "contracts" / "fixtures" / "gaps.sample.geojson"

# Matrices returned by the mocked OSRM transport, matching the sample fixture.
# P0420F -> H004 is unreachable (None).
POINT_MATRIX: list[list[tuple[float, float] | None]] = [
    [(1320.0, 18400.0), (480.0, 6000.0), (300.0, 3500.0), None],
    [(2700.0, 36000.0), (600.0, 8000.0), (900.0, 12000.0), (720.0, 9000.0)],
]
H2H_MATRIX: list[list[tuple[float, float] | None]] = [
    [(0.0, 0.0), (1600.0, 25000.0), (1700.0, 26000.0), (1250.0, 21500.0)],
    [(1500.0, 24000.0), (0.0, 0.0), (1000.0, 15000.0), (1150.0, 16500.0)],
    [(1400.0, 22000.0), (1200.0, 17000.0), (0.0, 0.0), (1050.0, 15500.0)],
    [(1200.0, 21000.0), (1100.0, 16000.0), (1300.0, 18000.0), (0.0, 0.0)],
]


def _invoke(capsys: pytest.CaptureFixture[str], argv: list[str]) -> tuple[int, str, str]:
    code = main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def _query(path: Path, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def _execute(path: Path, sql: str, params: tuple[Any, ...] = ()) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()


def _fresh_db(tmp_path: Path, name: str = "cli.db") -> Path:
    path = tmp_path / name
    conn = build_sample_db(path)
    conn.close()
    return path


def _install_transport(
    monkeypatch: pytest.MonkeyPatch, *, error: Exception | None = None
) -> dict[str, Any]:
    """Wrap the real OSRM client with an in-memory mocked HTTP transport.

    Keeping the real ``OSRMTableClient`` in place verifies that CLI arguments
    reach the real client while avoiding any network dependency.
    """
    state: dict[str, Any] = {"clients": [], "urls": [], "timeouts": [], "error": error}

    def transport(url: str, timeout: float) -> dict[str, Any]:
        state["urls"].append(url)
        state["timeouts"].append(timeout)
        if state["error"] is not None:
            raise state["error"]
        parsed = urlsplit(url)
        query = parse_qs(parsed.query)
        coordinate_text = parsed.path.rsplit("/driving/", 1)[-1]
        coords = [
            tuple(float(value) for value in item.split(","))
            for item in coordinate_text.split(";")
        ]
        sources = [int(value) for value in query["sources"][0].split(";")]
        destinations = [
            int(value) for value in query["destinations"][0].split(";")
        ]
        if len(sources) == 2 and len(destinations) == 4:
            matrix = POINT_MATRIX
        elif len(sources) == 4 and len(destinations) == 4:
            matrix = H2H_MATRIX
        else:
            raise AssertionError(
                f"unexpected mocked matrix {len(sources)}x{len(destinations)}"
            )
        durations: list[list[float | None]] = []
        distances: list[list[float | None]] = []
        for row_index in range(len(sources)):
            duration_row: list[float | None] = []
            distance_row: list[float | None] = []
            for col_index in range(len(destinations)):
                cell = matrix[row_index][col_index]
                if cell is None:
                    duration_row.append(None)
                    distance_row.append(None)
                else:
                    duration_row.append(cell[0])
                    distance_row.append(cell[1])
            durations.append(duration_row)
            distances.append(distance_row)
        return {
            "code": "Ok",
            "durations": durations,
            "distances": distances,
            "sources": [
                {"location": list(coords[index]), "distance": 0.0}
                for index in sources
            ],
            "destinations": [
                {"location": list(coords[index]), "distance": 0.0}
                for index in destinations
            ],
        }

    real_client = OSRMTableClient

    def factory(base_url: str | None = None, **kwargs: Any) -> OSRMTableClient:
        options = dict(kwargs)
        options["transport"] = transport
        client = real_client(base_url, **options)
        state["clients"].append(client)
        return client

    monkeypatch.setattr("pipeline.routing.OSRMTableClient", factory)
    return state


# ---------------------------------------------------------------------------
# Basic dispatch, help and argument validation


def test_no_command_and_unknown_command_exit_two(capsys):
    code, out, err = _invoke(capsys, [])
    assert code == 2
    assert out == ""
    assert err.strip() == USAGE

    code, out, err = _invoke(capsys, ["bogus"])
    assert code == 2
    assert out == ""
    assert "invalid choice" in err and "bogus" in err
    assert "Traceback" not in err

    code, out, err = _invoke(capsys, ["route", "--no-such-flag"])
    assert code == 2
    assert "unrecognized arguments" in err
    assert "Traceback" not in err

    code, out, err = _invoke(capsys, ["route", "extra-positional"])
    assert code == 2
    assert "unrecognized arguments" in err

    code, out, err = _invoke(capsys, ["--unknown-global-option"])
    assert code == 2
    assert "unrecognized arguments" in err


def test_help_lists_every_command_and_its_options(capsys):
    code, out, err = _invoke(capsys, ["--help"])
    assert code == 0 and err == ""
    assert "usage: python -m pipeline" in out
    for command in COMMANDS:
        assert command in out

    expected_options = {
        "ingest": ["--db", "--database-url"],
        "corridor": ["--db", "--database-url"],
        "route": [
            "--db",
            "--database-url",
            "--corridor",
            "--run-id",
            "--osrm-url",
            "--timeout",
            "--max-retries",
            "--retry-backoff",
            "--max-locations",
            "--bearing-range",
            "--osm-date",
            "--rules-version",
            "--engine",
            "--stabilise-min",
            "--rules-path",
            "--speeds-path",
        ],
        "gaps": [
            "--db",
            "--corridor",
            "--run-id",
            "--category",
            "--period",
            "--output-dir",
            "--pack-version",
            "--rules-path",
            "--speeds-path",
        ],
        "pack": [
            "--db",
            "--corridor",
            "--run-id",
            "--version",
            "--output-dir",
            "--rules-path",
            "--speeds-path",
            "--publish",
            "--rollback",
        ],
        "whatif": [
            "--db",
            "--corridor",
            "--category",
            "--period",
            "--stabilise-min",
            "--request",
        ],
    }
    for command in COMMANDS:
        code, out, err = _invoke(capsys, [command, "--help"])
        assert code == 0, (command, err)
        assert err == ""
        assert f"usage: python -m pipeline {command}" in out
        for option in expected_options[command]:
            assert option in out, (command, option)


def test_module_entrypoint_returns_usage_exit_code():
    environment = os.environ.copy()
    environment.pop("DATABASE_URL", None)
    environment.pop("VITE_CORRIDOR_ID", None)
    completed = subprocess.run(
        [sys.executable, "-m", "pipeline"],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 2
    assert completed.stdout == ""
    assert USAGE in completed.stderr
    assert "Traceback" not in completed.stderr


@pytest.mark.parametrize(
    "arguments,needle",
    [
        (["--timeout", "0"], "value must be positive"),
        (["--timeout", "-1"], "value must be positive"),
        (["--timeout", "abc"], "expected a number"),
        (["--timeout", "nan"], "finite"),
        (["--timeout", "inf"], "finite"),
        (["--max-retries", "-1"], "non-negative"),
        (["--max-retries", "1.5"], "expected an integer"),
        (["--retry-backoff", "-0.1"], "non-negative"),
        (["--retry-backoff", "nan"], "finite"),
        (["--retry-backoff", "inf"], "finite"),
        (["--max-locations", "1"], "at least 2"),
        (["--max-locations", "2.5"], "expected an integer"),
        (["--bearing-range", "181"], "between 0 and 180"),
        (["--bearing-range", "-1"], "non-negative"),
        (["--stabilise-min", "60"], "invalid choice"),
        (["--engine"], "expected one argument"),
    ],
)
def test_route_argparse_rejects_invalid_values(tmp_path, capsys, arguments, needle):
    code, out, err = _invoke(
        capsys,
        ["route", "--db", str(tmp_path / "unused.db"), *arguments],
    )
    assert code == 2
    assert out == ""
    assert needle in err
    assert "Traceback" not in err


@pytest.mark.parametrize(
    "arguments,needle",
    [
        (["gaps", "--category", "blue"], "invalid choice"),
        (["gaps", "--period", "dusk"], "invalid choice"),
        (["whatif", "--category", "blue"], "invalid choice"),
        (["whatif", "--period", "noon"], "invalid choice"),
        (["whatif", "--stabilise-min", "45"], "invalid choice"),
        (["gaps", "--run-id"], "expected one argument"),
        (["pack", "--rollback"], "expected one argument"),
    ],
)
def test_choice_arguments_are_validated(tmp_path, capsys, arguments, needle):
    code, out, err = _invoke(capsys, arguments)
    assert code == 2
    assert out == ""
    assert needle in err
    assert "Traceback" not in err


# ---------------------------------------------------------------------------
# Database, config and corridor prerequisites


def test_missing_database_reports_clear_error_for_every_stage(tmp_path, capsys, monkeypatch):
    missing = tmp_path / "missing.db"
    output_root = tmp_path / "out"
    monkeypatch.delenv("DATABASE_URL", raising=False)

    commands = [
        [
            "route",
            "--db",
            str(missing),
            "--corridor",
            "corridor-x",
            "--run-id",
            "r1",
        ],
        [
            "gaps",
            "--db",
            str(missing),
            "--corridor",
            "corridor-x",
            "--pack-version",
            "2026.12.1",
            "--output-dir",
            str(output_root / "gaps"),
        ],
        [
            "pack",
            "--db",
            str(missing),
            "--corridor",
            "corridor-x",
            "--output-dir",
            str(output_root / "packs"),
        ],
    ]
    for argv in commands:
        code, out, err = _invoke(capsys, argv)
        assert code == 1, argv
        assert out == ""
        assert "database not found" in err
        assert str(missing) in err
        assert "Traceback" not in err
    assert not output_root.exists()

    # --database-url is an alias for --db.
    code, out, err = _invoke(
        capsys,
        [
            "gaps",
            "--database-url",
            "sqlite:///" + missing.as_posix(),
            "--corridor",
            "corridor-x",
            "--pack-version",
            "2026.12.1",
            "--output-dir",
            str(output_root / "gaps"),
        ],
    )
    assert code == 1 and "database not found" in err

    # Unsupported URL schemes are rejected before any database is opened.
    code, out, err = _invoke(
        capsys,
        [
            "pack",
            "--db",
            "postgres://example/db",
            "--corridor",
            "corridor-x",
            "--output-dir",
            str(output_root / "packs"),
        ],
    )
    assert code == 1
    assert "unsupported database URL" in err
    assert not output_root.exists()


def test_database_url_environment_is_used_when_db_flag_is_omitted(tmp_path, capsys, monkeypatch):
    missing = tmp_path / "env-missing.db"
    monkeypatch.setenv("DATABASE_URL", str(missing))
    code, _out, err = _invoke(
        capsys,
        [
            "gaps",
            "--corridor",
            "corridor-x",
            "--pack-version",
            "2026.12.1",
            "--output-dir",
            str(tmp_path / "gaps"),
        ],
    )
    assert code == 1
    assert "database not found" in err
    assert str(missing) in err
    assert not (tmp_path / "gaps").exists()


def test_m1_ingest_and_corridor_entry_points_populate_temporary_database(
    tmp_path, capsys, monkeypatch
):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    database = tmp_path / "m1-cli.db"

    code, out, err = _invoke(capsys, ["ingest", "--db", str(database)])
    assert code == 0 and err == ""
    assert "ingest:" in out and "sources=13" in out
    assert "hospitals=120" in out and "designations=135" in out
    assert "rule_set=0.1-demo(inserted)" in out

    code, out, err = _invoke(capsys, ["corridor", "--db", str(database)])
    assert code == 0 and err == ""
    assert "corridor: corridor-x" in out
    assert "demand_points=188" in out
    assert "black_spot=NULL" in out
    assert "Traceback" not in err
    assert "DATABASE_URL" not in os.environ

    assert _query(database, "SELECT COUNT(*) AS n FROM hospital")[0]["n"] == 120
    assert _query(database, "SELECT COUNT(*) AS n FROM designation")[0]["n"] == 135
    assert (
        _query(database, "SELECT COUNT(*) AS n FROM demand_point")[0]["n"] == 188
    )
    rule = _query(database, "SELECT status FROM rule_set WHERE version='0.1-demo'")
    assert [row["status"] for row in rule] == ["draft"]


def test_m1_stages_call_existing_entry_points_with_db_environment(tmp_path, capsys, monkeypatch):
    import pipeline.corridor
    import pipeline.ingest

    database = tmp_path / "m1.db"
    seen: dict[str, Any] = {}

    def fake_ingest_main() -> None:
        seen["ingest"] = os.environ.get("DATABASE_URL")

    def fake_corridor_main() -> int:
        seen["corridor"] = os.environ.get("DATABASE_URL")
        return 7

    monkeypatch.setattr(pipeline.ingest, "main", fake_ingest_main)
    monkeypatch.setattr(pipeline.corridor, "main", fake_corridor_main)

    # Existing DATABASE_URL is temporarily replaced and then restored.
    monkeypatch.setenv("DATABASE_URL", "sqlite:///original.db")
    code, out, err = _invoke(capsys, ["ingest", "--db", str(database)])
    assert (code, out, err) == (0, "", "")
    assert seen["ingest"] == str(database)
    assert os.environ["DATABASE_URL"] == "sqlite:///original.db"

    code, out, err = _invoke(capsys, ["corridor", "--database-url", str(database)])
    assert (code, out, err) == (7, "", "")
    assert seen["corridor"] == str(database)
    assert os.environ["DATABASE_URL"] == "sqlite:///original.db"

    # When no DATABASE_URL existed, it is removed again afterwards.
    monkeypatch.delenv("DATABASE_URL", raising=False)
    code, out, err = _invoke(capsys, ["ingest", "--db", str(database)])
    assert code == 0 and out == "" and err == ""
    assert seen["ingest"] == str(database)
    assert "DATABASE_URL" not in os.environ


def test_m1_stage_missing_entry_point_and_import_error_are_reported(capsys, monkeypatch):
    import importlib

    import pipeline.ingest
    from pipeline import cli

    monkeypatch.delattr(pipeline.ingest, "main", raising=False)
    code, out, err = _invoke(capsys, ["ingest"])
    assert code == 1
    assert out == ""
    assert "has no main() entry point" in err
    assert "Traceback" not in err

    # Restore the real attribute before simulating an import failure.
    monkeypatch.undo()
    real_import = importlib.import_module

    def failing_import(name: str, package: str | None = None) -> Any:
        if name == "pipeline.ingest":
            raise ImportError("simulated missing module")
        return real_import(name, package=package)

    monkeypatch.setattr(cli.importlib, "import_module", failing_import)
    code, out, err = _invoke(capsys, ["ingest"])
    assert code == 1
    assert out == ""
    assert "cannot import M1 stage ingest" in err
    assert "simulated missing module" in err
    assert "Traceback" not in err


def test_corridor_selection_precedence_and_config_errors(tmp_path, capsys, monkeypatch):
    database = _fresh_db(tmp_path)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    # Invalid --corridor value is rejected clearly.
    code, out, err = _invoke(
        capsys,
        ["gaps", "--db", str(database), "--corridor", "   ", "--pack-version", "2026.12.1"],
    )
    assert code == 1
    assert out == ""
    assert "--corridor must be non-empty" in err

    # Environment corridor overrides config and is looked up in the database.
    monkeypatch.setenv("VITE_CORRIDOR_ID", "env-corridor")
    code, out, err = _invoke(
        capsys,
        ["gaps", "--db", str(database), "--pack-version", "2026.12.1"],
    )
    assert code == 1
    assert "env-corridor" in err
    assert "no routing run found" in err

    # An explicit flag overrides the environment variable.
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
            str(tmp_path / "gaps"),
        ],
    )
    assert code == 0, err

    # Missing / incomplete corridor configuration is a clean error.
    monkeypatch.delenv("VITE_CORRIDOR_ID", raising=False)
    from pipeline import cli
    from pipeline._common import ConfigError

    def missing_config() -> dict[str, Any]:
        raise ConfigError("configuration file not found: config/corridor.yaml")

    monkeypatch.setattr(cli, "read_corridor_config", missing_config)
    code, out, err = _invoke(
        capsys,
        ["gaps", "--db", str(database), "--pack-version", "2026.12.1"],
    )
    assert code == 1
    assert "configuration file not found" in err
    assert "Traceback" not in err

    monkeypatch.setattr(cli, "read_corridor_config", dict)
    code, out, err = _invoke(
        capsys,
        ["gaps", "--db", str(database), "--pack-version", "2026.12.1"],
    )
    assert code == 1
    assert "could not determine corridor id" in err


# ---------------------------------------------------------------------------
# route


def test_route_command_success_persists_run_and_options(tmp_path, capsys, monkeypatch):
    database = _fresh_db(tmp_path)
    speeds = tmp_path / "speeds.yaml"
    speeds.write_text(
        "day: 1.2\nnight: 1.5\nnight_from: '20:00'\nnight_to: '06:00'\n"
        "stabilise_scenarios_min: [30, 120]\nhandover_min: 0\n",
        encoding="utf-8",
    )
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
            "cli-route-1",
            "--osrm-url",
            "http://osrm.test:5000/",
            "--timeout",
            "2.5",
            "--max-retries",
            "1",
            "--retry-backoff",
            "0.25",
            "--max-locations",
            "10",
            "--bearing-range",
            "45",
            "--osm-date",
            "2026-12-01",
            "--engine",
            "osrm-test",
            "--stabilise-min",
            "120",
            "--rules-version",
            "0.1-demo",
            "--speeds-path",
            str(speeds),
        ],
    )
    assert code == 0, err
    assert err == ""
    assert out == (
        "route: stored run cli-route-1 for corridor-x "
        "(2 points x 4 hospitals, 7 travel rows, 12 h2h rows; 1 unreachable)\n"
    )

    assert len(state["clients"]) == 1
    client = state["clients"][0]
    assert client.base_url == "http://osrm.test:5000"
    assert client.timeout == 2.5
    assert client.max_retries == 1
    assert client.retry_backoff_s == 0.25
    assert client.max_locations == 10
    assert client.bearing_range == 45
    assert client.max_snap_distance_m == 5000.0
    assert state["timeouts"] == [2.5, 2.5]
    assert len(state["urls"]) == 2
    assert "sources=0;1" in state["urls"][0]
    assert "destinations=2;3;4;5" in state["urls"][0]
    assert "annotations=duration,distance" in state["urls"][0]
    assert "bearings=" in state["urls"][0]
    assert "bearings=" not in state["urls"][1]

    run = _query(database, "SELECT * FROM run WHERE id = 'cli-route-1'")[0]
    assert run["corridor_id"] == "corridor-x"
    assert run["osm_date"] == "2026-12-01"
    assert run["engine"] == "osrm-test"
    assert run["speed_day"] == 1.2
    assert run["speed_night"] == 1.5
    assert run["stabilise_min"] == 120
    assert run["rules_version"] == "0.1-demo"
    assert run["started_at"].endswith("Z")
    notes = json.loads(run["notes"])
    assert notes["complete"] is True
    assert notes["bearing_constraints_applied"] is True
    assert notes["travel_stored"] == 7
    assert notes["hospital_travel_stored"] == 12
    assert notes["unreachable_travel"] == ["P0420F->H004"]
    assert notes["unreachable_hospital_travel"] == []

    # Base routing seconds/metres are stored unmodified (no speed multiplier).
    travel_rows = _query(
        database, "SELECT * FROM travel WHERE run_id = 'cli-route-1'"
    )
    assert len(travel_rows) == 7
    by_pair = {(row["from_id"], row["hospital_id"]): row for row in travel_rows}
    assert by_pair[("P0800F", "H004")]["seconds"] == 720
    assert by_pair[("P0800F", "H004")]["metres"] == 9000
    assert by_pair[("P0420F", "H001")]["seconds"] == 1320
    assert ("P0420F", "H004") not in by_pair

    h2h_rows = _query(
        database, "SELECT * FROM hospital_travel WHERE run_id = 'cli-route-1'"
    )
    assert len(h2h_rows) == 12
    h2h = {(row["from_hospital"], row["to_hospital"]): row for row in h2h_rows}
    assert (h2h[("H002", "H001")]["seconds"], h2h[("H002", "H001")]["metres"]) == (
        1500,
        24000,
    )
    assert (h2h[("H001", "H002")]["seconds"], h2h[("H001", "H002")]["metres"]) == (
        1600,
        25000,
    )
    assert ("H001", "H001") not in h2h

    # Existing sample run rows are untouched (8 stored pairs, including H004).
    assert len(_query(database, "SELECT * FROM travel WHERE run_id = ?", (SAMPLE_RUN,))) == 8
    sample_row = _query(
        database,
        "SELECT seconds FROM travel WHERE run_id=? AND from_id='P0420F' AND hospital_id='H001'",
        (SAMPLE_RUN,),
    )[0]
    assert sample_row["seconds"] == 1320


def test_route_defaults_and_repeated_runs_do_not_collide(tmp_path, capsys, monkeypatch):
    database = _fresh_db(tmp_path)
    monkeypatch.delenv("OSRM_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    # Empty VITE_CORRIDOR_ID falls back to config/corridor.yaml (corridor-x).
    monkeypatch.setenv("VITE_CORRIDOR_ID", "")
    state = _install_transport(monkeypatch)

    code, out, err = _invoke(capsys, ["route", "--db", str(database)])
    assert code == 0, err
    first_ids = re.findall(r"stored run (\S+) for corridor-x", out)
    assert len(first_ids) == 1
    first_run = first_ids[0]

    code, out, err = _invoke(
        capsys, ["route", "--db", str(database), "--corridor", "corridor-x"]
    )
    assert code == 0, err
    second_ids = re.findall(r"stored run (\S+) for corridor-x", out)
    assert len(second_ids) == 1
    second_run = second_ids[0]
    assert first_run != second_run
    assert "1 unreachable" in out

    assert len(state["clients"]) == 2
    for client in state["clients"]:
        assert client.base_url == "http://localhost:5000"
        assert client.timeout == 10.0
        assert client.max_retries == 2
        assert client.retry_backoff_s == 0.5
        assert client.max_locations == 100
        assert client.bearing_range == 90
        assert client.max_snap_distance_m == 5000.0
    assert len(state["urls"]) == 4
    assert state["timeouts"] == [10.0] * 4

    runs = _query(database, "SELECT * FROM run ORDER BY id")
    assert {row["id"] for row in runs} == {SAMPLE_RUN, first_run, second_run}
    for run_id in (first_run, second_run):
        run = _query(database, "SELECT * FROM run WHERE id=?", (run_id,))[0]
        assert run["corridor_id"] == "corridor-x"
        assert run["engine"] == "osrm"
        assert run["speed_day"] == 1.0
        assert run["speed_night"] == 1.0
        assert run["stabilise_min"] == 30
        assert run["rules_version"] == "0.1-demo"
        assert date.fromisoformat(run["osm_date"]).isoformat() == run["osm_date"]
        assert len(_query(database, "SELECT * FROM travel WHERE run_id=?", (run_id,))) == 7
        assert (
            len(
                _query(
                    database,
                    "SELECT * FROM hospital_travel WHERE run_id=?",
                    (run_id,),
                )
            )
            == 12
        )


def test_route_osrm_url_environment_is_used(tmp_path, capsys, monkeypatch):
    database = _fresh_db(tmp_path)
    monkeypatch.setenv("OSRM_URL", "http://env-osrm.test:5000")
    state = _install_transport(monkeypatch)
    code, _out, err = _invoke(
        capsys, ["route", "--db", str(database), "--corridor", "corridor-x", "--run-id", "env-url"]
    )
    assert code == 0, err
    assert state["clients"][0].base_url == "http://env-osrm.test:5000"


def test_route_errors_are_reported_without_partial_writes(tmp_path, capsys, monkeypatch):
    database = _fresh_db(tmp_path)
    monkeypatch.delenv("OSRM_URL", raising=False)
    state = _install_transport(monkeypatch)

    # Unknown corridor.
    code, out, err = _invoke(
        capsys,
        ["route", "--db", str(database), "--corridor", "nope", "--run-id", "never"],
    )
    assert code == 1
    assert out == ""
    assert "corridor not found" in err and "nope" in err
    assert "Traceback" not in err
    assert _query(database, "SELECT * FROM run WHERE id='never'") == []
    assert state["urls"] == []

    # Duplicate run id.
    code, out, err = _invoke(
        capsys,
        ["route", "--db", str(database), "--corridor", "corridor-x", "--run-id", SAMPLE_RUN],
    )
    assert code == 1
    assert "already exists" in err
    assert SAMPLE_RUN in err
    assert "Traceback" not in err
    assert len(_query(database, "SELECT * FROM run")) == 1
    assert len(_query(database, "SELECT * FROM travel WHERE run_id=?", (SAMPLE_RUN,))) == 8

    # Invalid OSM date.
    before_urls = len(state["urls"])
    code, out, err = _invoke(
        capsys,
        [
            "route",
            "--db",
            str(database),
            "--corridor",
            "corridor-x",
            "--run-id",
            "bad-date",
            "--osm-date",
            "2026-13-01",
        ],
    )
    assert code == 1
    assert out == ""
    assert "invalid osm_date" in err
    assert "Traceback" not in err
    assert len(state["urls"]) == before_urls
    assert _query(database, "SELECT * FROM run WHERE id='bad-date'") == []

    # Unknown rules version (config fallback version mismatch).
    code, out, err = _invoke(
        capsys,
        [
            "route",
            "--db",
            str(database),
            "--corridor",
            "corridor-x",
            "--run-id",
            "bad-rules",
            "--rules-version",
            "9.9",
        ],
    )
    assert code == 1
    assert "9.9" in err
    assert "Traceback" not in err
    assert len(state["urls"]) == before_urls
    assert _query(database, "SELECT * FROM run WHERE id='bad-rules'") == []

    # Blank engine.
    code, out, err = _invoke(
        capsys,
        [
            "route",
            "--db",
            str(database),
            "--corridor",
            "corridor-x",
            "--run-id",
            "blank-engine",
            "--engine",
            "   ",
        ],
    )
    assert code == 1
    assert "engine" in err
    assert "Traceback" not in err
    assert _query(database, "SELECT * FROM run WHERE id='blank-engine'") == []


def test_route_osrm_failure_leaves_no_run_and_reports_error(tmp_path, capsys, monkeypatch):
    database = _fresh_db(tmp_path)
    monkeypatch.delenv("OSRM_URL", raising=False)
    state = _install_transport(monkeypatch, error=TimeoutError("simulated outage"))

    code, out, err = _invoke(
        capsys,
        [
            "route",
            "--db",
            str(database),
            "--corridor",
            "corridor-x",
            "--run-id",
            "failed-run",
            "--max-retries",
            "0",
            "--retry-backoff",
            "0",
        ],
    )
    assert code == 1
    assert out == ""
    assert "OSRM request failed after retries" in err
    assert "simulated outage" in err
    assert "Traceback" not in err
    assert len(state["urls"]) == 1
    assert len(_query(database, "SELECT * FROM run")) == 1
    assert _query(database, "SELECT * FROM run WHERE id='failed-run'") == []
    assert _query(database, "SELECT * FROM travel WHERE run_id='failed-run'") == []
    assert (
        _query(database, "SELECT * FROM hospital_travel WHERE run_id='failed-run'")
        == []
    )


# ---------------------------------------------------------------------------
# gaps


def test_gaps_single_combination_matches_fixture_and_is_idempotent(
    tmp_path, capsys, monkeypatch
):
    database = _fresh_db(tmp_path)
    monkeypatch.delenv("VITE_CORRIDOR_ID", raising=False)
    output_dir = tmp_path / "gaps"
    argv = [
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
    ]
    code, out, err = _invoke(capsys, argv)
    assert code == 0, err
    assert err == ""
    assert out == (
        "gaps: red_day median=26.0 worst=35.0 km_with_gap=2.0/2.0 "
        "over10=2.0 over20=1.0 over30=1.0\n"
    )

    target = output_dir / "corridor-x" / "red_day.geojson"
    assert target.exists()
    collection = json.loads(target.read_text(encoding="utf-8"))
    fixture = json.loads(GAP_FIXTURE.read_text(encoding="utf-8"))
    assert collection["type"] == "FeatureCollection"
    assert collection["summary"] == fixture["summary"]
    assert collection["meta"] == fixture["meta"]
    assert len(collection["features"]) == len(fixture["features"])
    assert collection["meta"] == {
        "run_id": SAMPLE_RUN,
        "pack_version": "2026.12.1",
        "rules_version": "0.1-demo",
        "osm_date": "2026-12-01",
        "synthetic": True,
        "assumptions": {
            "speed_day": 1.0,
            "speed_night": 1.0,
            "stabilise_min": [30, 120],
        },
    }

    rows = _query(
        database,
        "SELECT * FROM gap_result WHERE run_id=? AND category='red' AND period='day' "
        "ORDER BY demand_point_id",
        (SAMPLE_RUN,),
    )
    assert len(rows) == 2
    by_point = {row["demand_point_id"]: row for row in rows}
    p0420 = by_point["P0420F"]
    assert p0420["emergency_id"] == "H003"
    assert p0420["emergency_sec"] == 300
    assert p0420["suitable_id"] == "H001"
    assert p0420["suitable_sec"] == 1320
    assert p0420["gap_min"] == pytest.approx(17.0)
    p0800 = by_point["P0800F"]
    assert p0800["emergency_id"] == "H002"
    assert p0800["emergency_sec"] == 600
    assert p0800["suitable_id"] == "H001"
    assert p0800["suitable_sec"] == 2700
    assert p0800["gap_min"] == pytest.approx(35.0)

    # Re-running replaces rows instead of duplicating them and rewrites output.
    code, out, err = _invoke(capsys, argv)
    assert code == 0, err
    assert _query(
        database,
        "SELECT * FROM gap_result WHERE run_id=? AND category='red' AND period='day'",
        (SAMPLE_RUN,),
    )
    assert (
        len(
            _query(
                database,
                "SELECT * FROM gap_result WHERE run_id=? AND category='red' AND period='day'",
                (SAMPLE_RUN,),
            )
        )
        == 2
    )
    assert json.loads(target.read_text(encoding="utf-8"))["summary"] == fixture["summary"]
    assert list(target.parent.glob(".*.tmp-*")) == []


def test_gaps_all_combinations_and_incomplete_run_prerequisite(tmp_path, capsys):
    database = _fresh_db(tmp_path)
    output_dir = tmp_path / "gaps-all"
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
            "--output-dir",
            str(output_dir),
        ],
    )
    assert code == 0, err
    assert err == ""
    lines = out.splitlines()
    expected_keys = [
        f"{category}_{period}"
        for category in ("red", "yellow", "green")
        for period in ("day", "night")
    ]
    assert len(lines) == 6
    for line, key in zip(lines, expected_keys):
        assert line.startswith(f"gaps: {key} median=")
        assert (output_dir / "corridor-x" / f"{key}.geojson").exists()
    assert len(list((output_dir / "corridor-x").glob("*.geojson"))) == 6
    rows = _query(
        database, "SELECT * FROM gap_result WHERE run_id=?", (SAMPLE_RUN,)
    )
    assert len(rows) == 12
    combos = {(row["category"], row["period"]) for row in rows}
    assert combos == {
        ("red", "day"),
        ("red", "night"),
        ("yellow", "day"),
        ("yellow", "night"),
        ("green", "day"),
        ("green", "night"),
    }
    for key in expected_keys:
        collection = json.loads(
            (output_dir / "corridor-x" / f"{key}.geojson").read_text(encoding="utf-8")
        )
        assert collection["meta"]["run_id"] == SAMPLE_RUN
        assert collection["meta"]["pack_version"] == "2026.12.1"
        assert collection["summary"]["category"] == key.split("_")[0]
        assert collection["summary"]["period"] == key.split("_")[1]

    # Incomplete run is rejected before any output is written.
    _execute(database, "UPDATE run SET notes = ? WHERE id = ?", (json.dumps({"complete": False}), SAMPLE_RUN))
    bad_dir = tmp_path / "gaps-incomplete"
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
            "--output-dir",
            str(bad_dir),
        ],
    )
    assert code == 1
    assert out == ""
    assert "incomplete" in err
    assert "Traceback" not in err
    assert not bad_dir.exists()


def test_gaps_requires_pack_release_or_explicit_pack_version(tmp_path, capsys):
    database = _fresh_db(tmp_path)
    no_pack_dir = tmp_path / "gaps-no-pack"
    code, out, err = _invoke(
        capsys,
        [
            "gaps",
            "--db",
            str(database),
            "--corridor",
            "corridor-x",
            "--output-dir",
            str(no_pack_dir),
        ],
    )
    assert code == 1
    assert out == ""
    assert "no pack release exists" in err
    assert "pack_version" in err
    assert "Traceback" not in err
    assert not no_pack_dir.exists()
    assert _query(database, "SELECT * FROM gap_result") == []

    # An explicit pack version still works on a database with no releases.
    explicit_dir = tmp_path / "gaps-explicit"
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
            str(explicit_dir),
        ],
    )
    assert code == 0, err
    collection = json.loads(
        (explicit_dir / "corridor-x" / "red_day.geojson").read_text(encoding="utf-8")
    )
    assert collection["meta"]["pack_version"] == "2026.12.1"


def test_gaps_prerequisite_failures_write_nothing(tmp_path, capsys):
    database = _fresh_db(tmp_path)
    out_root = tmp_path / "out"

    # Unknown run id.
    code, out, err = _invoke(
        capsys,
        [
            "gaps",
            "--db",
            str(database),
            "--corridor",
            "corridor-x",
            "--run-id",
            "missing-run",
            "--pack-version",
            "2026.12.1",
            "--output-dir",
            str(out_root / "unknown-run"),
        ],
    )
    assert code == 1
    assert out == ""
    assert "run not found" in err and "missing-run" in err
    assert "Traceback" not in err
    assert not (out_root / "unknown-run").exists()

    # Unknown corridor (no run).
    code, out, err = _invoke(
        capsys,
        [
            "gaps",
            "--db",
            str(database),
            "--corridor",
            "ghost-corridor",
            "--pack-version",
            "2026.12.1",
            "--output-dir",
            str(out_root / "ghost"),
        ],
    )
    assert code == 1
    assert out == ""
    assert "no routing run found" in err and "ghost-corridor" in err
    assert not (out_root / "ghost").exists()

    # Empty explicit pack version.
    code, out, err = _invoke(
        capsys,
        [
            "gaps",
            "--db",
            str(database),
            "--corridor",
            "corridor-x",
            "--pack-version",
            "",
            "--output-dir",
            str(out_root / "empty-version"),
        ],
    )
    assert code == 1
    assert "pack_version" in err
    assert not (out_root / "empty-version").exists()

    assert _query(database, "SELECT * FROM gap_result") == []


def test_gaps_pack_version_defaults_to_latest_release_and_cli_override(tmp_path, capsys):
    database = _fresh_db(tmp_path)
    packs_dir = tmp_path / "packs"
    code, _out, err = _invoke(
        capsys,
        [
            "pack",
            "--db",
            str(database),
            "--corridor",
            "corridor-x",
            "--version",
            "2026.12.4",
            "--output-dir",
            str(packs_dir),
        ],
    )
    assert code == 0, err

    gaps_dir = tmp_path / "gaps"
    code, _out, err = _invoke(
        capsys,
        [
            "gaps",
            "--db",
            str(database),
            "--corridor",
            "corridor-x",
            "--category",
            "red",
            "--period",
            "day",
            "--output-dir",
            str(gaps_dir),
        ],
    )
    assert code == 0, err
    default_file = json.loads(
        (gaps_dir / "corridor-x" / "red_day.geojson").read_text(encoding="utf-8")
    )
    assert default_file["meta"]["pack_version"] == "2026.12.4"

    override_dir = tmp_path / "gaps-override"
    code, _out, err = _invoke(
        capsys,
        [
            "gaps",
            "--db",
            str(database),
            "--corridor",
            "corridor-x",
            "--pack-version",
            "2027.01.9",
            "--category",
            "red",
            "--period",
            "day",
            "--output-dir",
            str(override_dir),
        ],
    )
    assert code == 0, err
    override_file = json.loads(
        (override_dir / "corridor-x" / "red_day.geojson").read_text(encoding="utf-8")
    )
    assert override_file["meta"]["pack_version"] == "2027.01.9"


def test_gaps_speeds_path_wires_handover_into_staged_seconds(tmp_path, capsys):
    database = _fresh_db(tmp_path)
    output_a = tmp_path / "gaps-a"
    code, _out, err = _invoke(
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
            str(output_a),
        ],
    )
    assert code == 0, err
    first = _query(
        database,
        "SELECT staged_sec_30, staged_sec_120, direct_sec FROM gap_result "
        "WHERE run_id=? AND demand_point_id='P0420F' AND category='red' AND period='day'",
        (SAMPLE_RUN,),
    )[0]
    assert first["direct_sec"] == 1320
    assert first["staged_sec_30"] == 3500
    assert first["staged_sec_120"] == 8900

    speeds = tmp_path / "speeds-handover.yaml"
    speeds.write_text(
        "day: 1.0\nnight: 1.0\nnight_from: '20:00'\nnight_to: '06:00'\n"
        "stabilise_scenarios_min: [30, 120]\nhandover_min: 10\n",
        encoding="utf-8",
    )
    output_b = tmp_path / "gaps-b"
    code, _out, err = _invoke(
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
            "--speeds-path",
            str(speeds),
            "--output-dir",
            str(output_b),
        ],
    )
    assert code == 0, err
    second = _query(
        database,
        "SELECT staged_sec_30, staged_sec_120, direct_sec FROM gap_result "
        "WHERE run_id=? AND demand_point_id='P0420F' AND category='red' AND period='day'",
        (SAMPLE_RUN,),
    )[0]
    assert second["direct_sec"] == 1320
    assert second["staged_sec_30"] == first["staged_sec_30"] + 600
    assert second["staged_sec_120"] == first["staged_sec_120"] + 600


# ---------------------------------------------------------------------------
# pack


def test_pack_build_publish_and_rollback_lifecycle(tmp_path, capsys):
    database = _fresh_db(tmp_path)
    packs_dir = tmp_path / "packs"
    base = [
        "pack",
        "--db",
        str(database),
        "--corridor",
        "corridor-x",
        "--output-dir",
        str(packs_dir),
    ]
    pack_dir = packs_dir / "corridor-x"

    # Build .7 (first release becomes current automatically, demo under draft rules).
    code, out, err = _invoke(capsys, [*base, "--version", "2026.12.7", "--run-id", SAMPLE_RUN])
    assert code == 0, err
    assert err == ""
    assert "pack: built corridor-x 2026.12.7" in out
    row7 = _query(
        database, "SELECT * FROM pack_release WHERE corridor_id='corridor-x' AND version='2026.12.7'"
    )[0]
    file7 = pack_dir / "2026.12.7.json"
    manifest7 = pack_dir / "manifest.json"
    assert file7.exists() and manifest7.exists()
    raw7 = file7.read_bytes()
    assert row7["sha256"] == hashlib.sha256(raw7).hexdigest()
    assert row7["size_bytes"] == len(raw7)
    assert row7["demo"] == 1
    assert row7["is_current"] == 1
    assert row7["run_id"] == SAMPLE_RUN
    assert row7["rules_version"] == "0.1-demo"
    assert Path(row7["file_path"]).resolve() == file7.resolve()
    assert json.loads(manifest7.read_text(encoding="utf-8"))["version"] == "2026.12.7"
    pack_obj7 = json.loads(raw7.decode("utf-8"))
    assert pack_obj7["demo"] is True
    assert pack_obj7["pack_id"] == "corridor-x"
    assert "sha256=" in out and "size=" in out and f"path={file7}" in out

    # Build .8 without --publish: .7 stays current and manifest stays .7.
    manifest7_bytes = manifest7.read_bytes()
    code, out, err = _invoke(capsys, [*base, "--version", "2026.12.8"])
    assert code == 0, err
    assert "pack: built corridor-x 2026.12.8" in out
    assert "pack: published" not in out
    row8 = _query(
        database, "SELECT * FROM pack_release WHERE corridor_id='corridor-x' AND version='2026.12.8'"
    )[0]
    assert row8["is_current"] == 0
    assert row8["demo"] == 1
    assert manifest7.read_bytes() == manifest7_bytes
    assert (pack_dir / "2026.12.8.json").exists()

    # Build .9 with --publish: both messages, .9 becomes current.
    code, out, err = _invoke(capsys, [*base, "--version", "2026.12.9", "--publish"])
    assert code == 0, err
    assert "pack: built corridor-x 2026.12.9" in out
    assert "pack: published 2026.12.9" in out
    rows = {
        row["version"]: row
        for row in _query(
            database, "SELECT * FROM pack_release WHERE corridor_id='corridor-x'"
        )
    }
    assert rows["2026.12.9"]["is_current"] == 1
    assert rows["2026.12.7"]["is_current"] == 0
    assert rows["2026.12.8"]["is_current"] == 0
    assert json.loads(manifest7.read_text(encoding="utf-8"))["version"] == "2026.12.9"

    # Rollback to .7 restores the manifest and current pointer; all files remain.
    code, out, err = _invoke(capsys, [*base, "--rollback", "2026.12.7"])
    assert code == 0, err
    assert out == (
        f"pack: rolled back corridor-x to 2026.12.7 "
        f"(sha256={row7['sha256']}, size={row7['size_bytes']})\n"
    )
    assert json.loads(manifest7.read_text(encoding="utf-8"))["version"] == "2026.12.7"
    rows = {
        row["version"]: row
        for row in _query(
            database, "SELECT * FROM pack_release WHERE corridor_id='corridor-x'"
        )
    }
    assert rows["2026.12.7"]["is_current"] == 1
    assert rows["2026.12.8"]["is_current"] == 0
    assert rows["2026.12.9"]["is_current"] == 0
    assert len(rows) == 3
    assert file7.exists() and (pack_dir / "2026.12.8.json").exists() and (pack_dir / "2026.12.9.json").exists()
    assert list(pack_dir.glob(".*.tmp-*")) == []

    # Rollback unknown version.
    code, out, err = _invoke(capsys, [*base, "--rollback", "2026.12.10"])
    assert code == 1
    assert out == ""
    assert "not found" in err
    assert "Traceback" not in err


def test_pack_speeds_path_and_demo_defaults(tmp_path, capsys):
    database = _fresh_db(tmp_path)
    speeds = tmp_path / "speeds-pack.yaml"
    speeds.write_text(
        "day: 1.2\nnight: 1.5\nnight_from: '19:30'\nnight_to: '05:30'\n"
        "stabilise_scenarios_min: [30, 120]\nhandover_min: 0\n",
        encoding="utf-8",
    )
    packs_dir = tmp_path / "packs"
    code, _out, err = _invoke(
        capsys,
        [
            "pack",
            "--db",
            str(database),
            "--corridor",
            "corridor-x",
            "--version",
            "2026.12.1",
            "--speeds-path",
            str(speeds),
            "--output-dir",
            str(packs_dir),
        ],
    )
    assert code == 0, err
    pack_obj = json.loads(
        (packs_dir / "corridor-x" / "2026.12.1.json").read_text(encoding="utf-8")
    )
    # Day/night multipliers come from the run row; night bounds from speeds config.
    assert pack_obj["speed"] == {
        "day": 1.0,
        "night": 1.0,
        "night_from": "19:30",
        "night_to": "05:30",
    }
    assert pack_obj["demo"] is True
    assert pack_obj["rules"]["status"] == "draft"


def test_pack_version_collision_and_invalid_versions(tmp_path, capsys):
    database = _fresh_db(tmp_path)
    packs_dir = tmp_path / "packs"
    base = [
        "pack",
        "--db",
        str(database),
        "--corridor",
        "corridor-x",
        "--output-dir",
        str(packs_dir),
    ]
    code, out, err = _invoke(capsys, [*base, "--version", "2026.12.5"])
    assert code == 0, err
    target = packs_dir / "corridor-x" / "2026.12.5.json"
    original = target.read_bytes()

    code, out, err = _invoke(capsys, [*base, "--version", "2026.12.5"])
    assert code == 1
    assert out == ""
    assert "already exists" in err
    assert "Traceback" not in err
    assert target.read_bytes() == original
    assert len(_query(database, "SELECT * FROM pack_release")) == 1

    for bad_version in ("1.2", "2026-12-1", "2026.13.1", ""):
        code, out, err = _invoke(capsys, [*base, "--version", bad_version])
        assert code == 1, bad_version
        assert out == ""
        assert "YYYY.MM.N" in err
        assert "Traceback" not in err
    assert len(_query(database, "SELECT * FROM pack_release")) == 1

    # Rollback flag conflicts are rejected.
    for extra in (["--publish"], ["--version", "2026.12.6"]):
        code, out, err = _invoke(capsys, [*base, "--rollback", "2026.12.5", *extra])
        assert code == 1
        assert out == ""
        assert "--rollback cannot be combined" in err
        assert "Traceback" not in err


def test_pack_prerequisite_failures_leave_no_artifacts(tmp_path, capsys):
    out_root = tmp_path / "out"

    # Incomplete run.
    incomplete_db = _fresh_db(tmp_path, "incomplete.db")
    _execute(
        incomplete_db,
        "UPDATE run SET notes = ? WHERE id = ?",
        (json.dumps({"complete": False}), SAMPLE_RUN),
    )
    code, out, err = _invoke(
        capsys,
        [
            "pack",
            "--db",
            str(incomplete_db),
            "--corridor",
            "corridor-x",
            "--version",
            "2026.12.1",
            "--output-dir",
            str(out_root / "incomplete"),
        ],
    )
    assert code == 1
    assert out == ""
    assert "incomplete" in err
    assert "Traceback" not in err
    assert not (out_root / "incomplete").exists()
    assert _query(incomplete_db, "SELECT * FROM pack_release") == []

    # Unknown run id.
    unknown_run_db = _fresh_db(tmp_path, "unknown-run.db")
    code, out, err = _invoke(
        capsys,
        [
            "pack",
            "--db",
            str(unknown_run_db),
            "--corridor",
            "corridor-x",
            "--run-id",
            "missing-run",
            "--version",
            "2026.12.1",
            "--output-dir",
            str(out_root / "unknown-run"),
        ],
    )
    assert code == 1
    assert "run not found" in err and "missing-run" in err
    assert not (out_root / "unknown-run").exists()
    assert _query(unknown_run_db, "SELECT * FROM pack_release") == []

    # Unknown corridor.
    unknown_corridor_db = _fresh_db(tmp_path, "unknown-corridor.db")
    code, out, err = _invoke(
        capsys,
        [
            "pack",
            "--db",
            str(unknown_corridor_db),
            "--corridor",
            "ghost-corridor",
            "--version",
            "2026.12.1",
            "--output-dir",
            str(out_root / "ghost"),
        ],
    )
    assert code == 1
    assert "corridor not found" in err and "ghost-corridor" in err
    assert not (out_root / "ghost").exists()
    assert _query(unknown_corridor_db, "SELECT * FROM pack_release") == []

    # Missing rule_set row.
    no_rules_db = _fresh_db(tmp_path, "no-rules.db")
    _execute(no_rules_db, "DELETE FROM rule_set")
    code, out, err = _invoke(
        capsys,
        [
            "pack",
            "--db",
            str(no_rules_db),
            "--corridor",
            "corridor-x",
            "--version",
            "2026.12.1",
            "--output-dir",
            str(out_root / "no-rules"),
        ],
    )
    assert code == 1
    assert "rule_set" in err
    assert "Traceback" not in err
    assert not (out_root / "no-rules").exists()
    assert _query(no_rules_db, "SELECT * FROM pack_release") == []


def test_pack_rollback_refuses_corrupted_release_and_keeps_current(tmp_path, capsys):
    database = _fresh_db(tmp_path)
    packs_dir = tmp_path / "packs"
    base = [
        "pack",
        "--db",
        str(database),
        "--corridor",
        "corridor-x",
        "--output-dir",
        str(packs_dir),
    ]
    assert _invoke(capsys, [*base, "--version", "2026.12.1"])[0] == 0
    assert _invoke(capsys, [*base, "--version", "2026.12.2", "--publish"])[0] == 0
    pack_dir = packs_dir / "corridor-x"
    manifest = pack_dir / "manifest.json"
    manifest_before = manifest.read_bytes()

    # Corrupt the older release without changing JSON syntax (trailing space):
    # the exact-byte SHA-256 no longer matches, so rollback must refuse and
    # leave .2 current.
    pack1 = pack_dir / "2026.12.1.json"
    pack1.write_bytes(pack1.read_bytes() + b" ")
    code, out, err = _invoke(capsys, [*base, "--rollback", "2026.12.1"])
    assert code == 1
    assert out == ""
    assert "sha256" in err
    assert "Traceback" not in err
    assert manifest.read_bytes() == manifest_before
    current = _query(
        database, "SELECT version FROM pack_release WHERE is_current=1"
    )
    assert [row["version"] for row in current] == ["2026.12.2"]

    # Syntax-corrupted bytes are also refused.
    pack1.write_bytes(b"corrupted pack bytes")
    code, out, err = _invoke(capsys, [*base, "--rollback", "2026.12.1"])
    assert code == 1
    assert "not valid UTF-8 JSON" in err
    assert manifest.read_bytes() == manifest_before

    # Missing artifact is also refused.
    pack1.unlink()
    code, out, err = _invoke(capsys, [*base, "--rollback", "2026.12.1"])
    assert code == 1
    assert out == ""
    assert "missing" in err
    assert manifest.read_bytes() == manifest_before
    assert [
        row["version"]
        for row in _query(
            database, "SELECT version FROM pack_release WHERE is_current=1"
        )
    ] == ["2026.12.2"]


def test_pack_rollback_refuses_non_demo_release_when_rules_are_draft(tmp_path, capsys):
    database = _fresh_db(tmp_path)
    _execute(
        database,
        "UPDATE rule_set SET status='approved', approved_by='Reviewer', "
        "approved_on='2026-12-15' WHERE version='0.1-demo'",
    )
    packs_dir = tmp_path / "packs"
    base = [
        "pack",
        "--db",
        str(database),
        "--corridor",
        "corridor-x",
        "--output-dir",
        str(packs_dir),
    ]
    assert _invoke(capsys, [*base, "--version", "2026.12.1"])[0] == 0
    assert _invoke(capsys, [*base, "--version", "2026.12.2", "--publish"])[0] == 0
    rows = _query(database, "SELECT * FROM pack_release ORDER BY version")
    assert [row["demo"] for row in rows] == [0, 0]
    manifest = packs_dir / "corridor-x" / "manifest.json"
    manifest_before = manifest.read_bytes()

    # Revoke approval: the non-demo releases must not become/remain current.
    _execute(
        database,
        "UPDATE rule_set SET status='draft', approved_by=NULL, approved_on=NULL "
        "WHERE version='0.1-demo'",
    )
    code, out, err = _invoke(capsys, [*base, "--rollback", "2026.12.1"])
    assert code == 1
    assert out == ""
    assert "refusing to publish a non-demo pack" in err
    assert "Traceback" not in err
    assert manifest.read_bytes() == manifest_before
    assert [
        row["version"]
        for row in _query(
            database, "SELECT version FROM pack_release WHERE is_current=1"
        )
    ] == ["2026.12.2"]


# ---------------------------------------------------------------------------
# whatif (stub + hooked implementation)


def test_whatif_run_function_receives_parsed_request_and_conn(
    tmp_path, capsys, monkeypatch
):
    import pipeline.whatif as whatif_module

    calls: list[dict[str, Any]] = []

    def fake_run_whatif(request: dict[str, Any], *, conn: Any = None) -> dict[str, Any]:
        calls.append({"request": request, "conn": conn})
        return {"ok": True, "echo": request}

    monkeypatch.setattr(whatif_module, "run_whatif", fake_run_whatif, raising=False)
    database = tmp_path / "whatif.db"
    code, out, err = _invoke(
        capsys,
        [
            "whatif",
            "--db",
            str(database),
            "--corridor",
            "corridor-x",
            "--category",
            "red",
            "--period",
            "night",
            "--stabilise-min",
            "120",
            "--request",
            '{"extra": 1, "category": "green"}',
        ],
    )
    expected_request = {
        "extra": 1,
        "category": "green",
        "corridor": "corridor-x",
        "period": "night",
        "stabilise_min": 120,
    }
    assert code == 0, err
    assert err == ""
    assert calls == [{"request": expected_request, "conn": str(database)}]
    assert out == json.dumps(
        {"ok": True, "echo": expected_request},
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    ) + "\n"


def test_whatif_request_can_be_loaded_from_file_and_corridor_defaults(
    tmp_path, capsys, monkeypatch
):
    import pipeline.whatif as whatif_module

    calls: list[dict[str, Any]] = []

    def fake_run_whatif(request: dict[str, Any], *, conn: Any = None) -> dict[str, Any]:
        calls.append({"request": request, "conn": conn})
        return {"received": request}

    monkeypatch.setattr(whatif_module, "run_whatif", fake_run_whatif, raising=False)
    request_file = tmp_path / "request.json"
    request_file.write_text(
        json.dumps({"corridor": "file-corridor", "category": "yellow"}),
        encoding="utf-8",
    )
    code, out, err = _invoke(
        capsys,
        ["whatif", "--db", "db-file", "--request", str(request_file)],
    )
    assert code == 0, err
    assert calls[-1] == {
        "request": {"corridor": "file-corridor", "category": "yellow"},
        "conn": "db-file",
    }
    assert out == json.dumps(
        {"received": {"corridor": "file-corridor", "category": "yellow"}},
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    ) + "\n"

    # No corridor in request or flag: config/corridor.yaml id is used.
    monkeypatch.delenv("VITE_CORRIDOR_ID", raising=False)
    code, out, err = _invoke(
        capsys,
        ["whatif", "--db", "db-file", "--request", '{"category": "red"}'],
    )
    assert code == 0, err
    assert calls[-1]["request"] == {"category": "red", "corridor": "corridor-x"}

    # Environment corridor is used when no request/flag supplies one.
    monkeypatch.setenv("VITE_CORRIDOR_ID", "env-corridor")
    code, out, err = _invoke(
        capsys,
        ["whatif", "--db", "db-file", "--request", '{"category": "red"}'],
    )
    assert code == 0, err
    assert calls[-1]["request"]["corridor"] == "env-corridor"

    # Explicit flag overrides the environment fallback.
    code, out, err = _invoke(
        capsys,
        [
            "whatif",
            "--db",
            "db-file",
            "--corridor",
            "flag-corridor",
            "--request",
            '{"category": "red"}',
        ],
    )
    assert code == 0, err
    assert calls[-1]["request"]["corridor"] == "flag-corridor"


def test_whatif_request_validation_errors(capsys, monkeypatch):
    import pipeline.whatif as whatif_module

    calls: list[Any] = []

    def fake_run_whatif(request: dict[str, Any], *, conn: Any = None) -> dict[str, Any]:
        calls.append(request)
        return {"ok": True}

    monkeypatch.setattr(whatif_module, "run_whatif", fake_run_whatif, raising=False)

    code, out, err = _invoke(capsys, ["whatif", "--request", "{not json"])
    assert code == 1
    assert out == ""
    assert "--request is not valid JSON" in err
    assert "Traceback" not in err

    for bad in ("[1, 2]", '"text"', "42", "null"):
        code, out, err = _invoke(capsys, ["whatif", "--request", bad])
        assert code == 1, bad
        assert out == ""
        assert "--request must be a JSON object" in err
        assert "Traceback" not in err

    # A nonexistent file path is not silently accepted as JSON.
    code, out, err = _invoke(
        capsys, ["whatif", "--request", str(Path("no-such-request.json"))]
    )
    assert code == 1
    assert out == ""
    assert "--request is not valid JSON" in err
    assert calls == []
