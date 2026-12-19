"""Command-line orchestration for the Golden Hour pipeline (Task 10).

Usage::

    python -m pipeline ingest
    python -m pipeline corridor
    python -m pipeline route
    python -m pipeline gaps
    python -m pipeline pack

Each stage can be run independently.  M1's ``ingest`` and ``corridor`` entry
points are called as-is; M2's routing, gap and pack stages are wired here.
"""

from __future__ import annotations

import argparse
import importlib
import json
import math
import os
import sqlite3
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from ._common import (
    VALID_CATEGORIES,
    VALID_PERIODS,
    PipelineError,
    read_corridor_config,
)
from .observability import (
    ObservabilityError,
    append_event,
    build_event,
    configured_log_path,
)

COMMANDS = ["ingest", "corridor", "route", "gaps", "pack", "whatif"]
USAGE = "usage: python -m pipeline {" + ",".join(COMMANDS) + "} [options]"


class _CliFailure(PipelineError):
    pass


def _positive_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected a number, got {value!r}") from exc
    if not math.isfinite(number):
        raise argparse.ArgumentTypeError("value must be a finite number")
    if number <= 0:
        raise argparse.ArgumentTypeError("value must be positive")
    return number


def _non_negative_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected a number, got {value!r}") from exc
    if not math.isfinite(number):
        raise argparse.ArgumentTypeError("value must be a finite number")
    if number < 0:
        raise argparse.ArgumentTypeError("value must be non-negative")
    return number


def _non_negative_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected an integer, got {value!r}") from exc
    if number < 0:
        raise argparse.ArgumentTypeError("value must be non-negative")
    return number


def _max_locations_int(value: str) -> int:
    number = _non_negative_int(value)
    if number < 2:
        raise argparse.ArgumentTypeError("value must be at least 2")
    return number


def _bearing_range_int(value: str) -> int:
    number = _non_negative_int(value)
    if number > 180:
        raise argparse.ArgumentTypeError("value must be between 0 and 180")
    return number


def _chosen_corridor(value: str | None) -> str:
    if value is not None:
        if not value.strip():
            raise _CliFailure("--corridor must be non-empty")
        return value
    env_value = os.getenv("VITE_CORRIDOR_ID")
    if env_value:
        return env_value
    config = read_corridor_config()
    corridor_id = config.get("id")
    if not isinstance(corridor_id, str) or not corridor_id:
        raise _CliFailure("could not determine corridor id from config/corridor.yaml")
    return corridor_id


@contextmanager
def _temporary_db_env(db: str | None) -> Iterator[None]:
    if db is None:
        yield
        return
    old = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = db
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = old


def _add_common_db(parser: argparse.ArgumentParser, *, corridor: bool = False) -> None:
    parser.add_argument(
        "--db",
        "--database-url",
        dest="db",
        default=None,
        metavar="URL_OR_PATH",
        help="SQLite database URL or file path (default: DATABASE_URL env or data/out/golden.db)",
    )
    parser.add_argument(
        "--log-file",
        default=None,
        metavar="PATH",
        help=(
            "Append one privacy-safe JSON event per command to PATH "
            "(default: PIPELINE_LOG_FILE env)"
        ),
    )
    if corridor:
        parser.add_argument(
            "--corridor",
            default=None,
            metavar="ID",
            help="Corridor id (default: VITE_CORRIDOR_ID env or config/corridor.yaml id)",
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m pipeline",
        description=(
            "Golden Hour data pipeline. Stages: ingest, corridor (M1); "
            "route, gaps, pack, whatif (M2)."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", metavar="command")

    for stage in ("ingest", "corridor"):
        sub = subparsers.add_parser(
            stage,
            help=f"Run M1 {stage} entry point (wires pipeline/{stage}.py)",
        )
        _add_common_db(sub)

    route = subparsers.add_parser(
        "route",
        help="Compute and store direction-aware OSRM routing matrices",
    )
    _add_common_db(route, corridor=True)
    route.add_argument("--run-id", default=None, metavar="ID", help="Explicit run id")
    route.add_argument(
        "--osrm-url",
        default=None,
        metavar="URL",
        help="OSRM base URL (default: OSRM_URL env or http://localhost:5000)",
    )
    route.add_argument("--timeout", type=_positive_float, default=10.0, metavar="SECONDS")
    route.add_argument("--max-retries", type=_non_negative_int, default=2, metavar="N")
    route.add_argument("--retry-backoff", type=_non_negative_float, default=0.5, metavar="SECONDS")
    route.add_argument("--max-locations", type=_max_locations_int, default=100, metavar="N")
    route.add_argument("--bearing-range", type=_bearing_range_int, default=90, metavar="DEG")
    route.add_argument("--osm-date", default=None, metavar="YYYY-MM-DD")
    route.add_argument("--rules-version", default=None, metavar="VERSION")
    route.add_argument("--engine", default="osrm", metavar="NAME")
    route.add_argument(
        "--engine-version",
        default=None,
        metavar="VERSION",
        help=(
            "Routing engine version recorded in run metadata "
            "(default: OSRM_VERSION env or unspecified)"
        ),
    )
    route.add_argument("--stabilise-min", type=int, choices=(30, 120), default=None)
    route.add_argument("--rules-path", default=None, metavar="PATH")
    route.add_argument("--speeds-path", default=None, metavar="PATH")

    gaps = subparsers.add_parser(
        "gaps",
        help="Compute gap results, summary statistics and GeoJSON for a run",
    )
    _add_common_db(gaps, corridor=True)
    gaps.add_argument("--run-id", default=None, metavar="ID", help="Routing run id (default: latest)")
    gaps.add_argument(
        "--category",
        choices=VALID_CATEGORIES,
        default=None,
        help="Single category (default: all three)",
    )
    gaps.add_argument(
        "--period",
        choices=VALID_PERIODS,
        default=None,
        help="Single period (default: day and night)",
    )
    gaps.add_argument("--output-dir", default=None, metavar="DIR")
    gaps.add_argument("--pack-version", default=None, metavar="VERSION")
    gaps.add_argument("--rules-path", default=None, metavar="PATH")
    gaps.add_argument("--speeds-path", default=None, metavar="PATH")

    pack = subparsers.add_parser(
        "pack",
        help="Build, validate, publish or rollback a versioned offline pack",
    )
    _add_common_db(pack, corridor=True)
    pack.add_argument("--run-id", default=None, metavar="ID", help="Routing run id (default: latest)")
    pack.add_argument("--version", default=None, metavar="YYYY.MM.N")
    pack.add_argument("--output-dir", default=None, metavar="DIR")
    pack.add_argument("--rules-path", default=None, metavar="PATH")
    pack.add_argument("--speeds-path", default=None, metavar="PATH")
    pack.add_argument(
        "--publish",
        action="store_true",
        help="Publish the newly built pack after validation",
    )
    pack.add_argument(
        "--rollback",
        default=None,
        metavar="VERSION",
        help="Rollback the current pack pointer to an existing version",
    )

    whatif = subparsers.add_parser(
        "whatif",
        help="Run a what-if scenario when pipeline/whatif.py is implemented",
    )
    _add_common_db(whatif, corridor=True)
    whatif.add_argument("--category", choices=VALID_CATEGORIES, default=None)
    whatif.add_argument("--period", choices=VALID_PERIODS, default=None)
    whatif.add_argument("--stabilise-min", type=int, choices=(30, 120), default=None)
    whatif.add_argument(
        "--request",
        default=None,
        metavar="JSON_OR_FILE",
        help="WhatIfRequest JSON string or path to a JSON file",
    )
    return parser


def _run_m1(stage: str, args: argparse.Namespace) -> int:
    try:
        module = importlib.import_module(f"pipeline.{stage}")
    except ImportError as exc:
        raise _CliFailure(f"cannot import M1 stage {stage}: {exc}") from exc
    entry = getattr(module, "main", None)
    if not callable(entry):
        raise _CliFailure(f"M1 stage {stage} has no main() entry point")
    with _temporary_db_env(args.db):
        try:
            result = entry()
        except NotImplementedError as exc:
            detail = str(exc) or "not implemented yet"
            raise _CliFailure(f"{stage} stage is not available: {detail}") from exc
    if isinstance(result, int):
        return result
    return 0


def _run_route(args: argparse.Namespace, report: dict[str, Any] | None = None) -> int:
    from . import routing

    report = report if report is not None else {}
    corridor = _chosen_corridor(args.corridor)
    report.update(
        {
            "corridor_id": corridor,
            "requested_run_id": args.run_id,
            "timeout_s": args.timeout,
            "max_retries": args.max_retries,
            "retry_backoff_s": args.retry_backoff,
            "max_locations": args.max_locations,
            "bearing_range": args.bearing_range,
            "engine": args.engine,
        }
    )
    summary = routing.run_routing(
        conn=args.db,
        corridor_id=corridor,
        run_id=args.run_id,
        osrm_url=args.osrm_url,
        timeout=args.timeout,
        max_retries=args.max_retries,
        retry_backoff_s=args.retry_backoff,
        max_locations=args.max_locations,
        bearing_range=args.bearing_range,
        rules_path=args.rules_path,
        speeds_path=args.speeds_path,
        rules_version=args.rules_version,
        osm_date=args.osm_date,
        engine=args.engine,
        engine_version=args.engine_version,
        stabilise_min=args.stabilise_min,
    )
    report.update(
        {
            "run_id": summary["run_id"],
            "started_at": summary["started_at"],
            "osm_date": summary["osm_date"],
            "engine": summary["engine"],
            "engine_version": summary.get("engine_version"),
            "rules_version": summary["rules_version"],
            "speed_day": summary["speed_day"],
            "speed_night": summary["speed_night"],
            "stabilise_min": summary["stabilise_min"],
            "demand_points": summary["demand_points"],
            "hospitals": summary["hospitals"],
            "travel_rows": summary["travel_rows"],
            "hospital_travel_rows": summary["hospital_travel_rows"],
            "unreachable_travel_count": len(summary["unreachable_travel"]),
            "unreachable_hospital_travel_count": len(
                summary["unreachable_hospital_travel"]
            ),
            "duration_ms": summary.get("duration_ms"),
            "validation_failures": summary.get("validation_failures", 0),
            "request_stats": summary.get("request_stats"),
            "warnings": list(summary.get("warnings", ())),
        }
    )
    print(
        "route: stored run {run_id} for {corridor_id} "
        "({demand_points} points x {hospitals} hospitals, "
        "{travel_rows} travel rows, {hospital_travel_rows} h2h rows; "
        "{unreachable} unreachable)".format(
            unreachable=(
                len(summary["unreachable_travel"])
                + len(summary["unreachable_hospital_travel"])
            ),
            **summary,
        )
    )
    return 0


def _run_gaps(args: argparse.Namespace, report: dict[str, Any] | None = None) -> int:
    from . import gap

    report = report if report is not None else {}
    corridor = _chosen_corridor(args.corridor)
    categories = [args.category] if args.category else list(VALID_CATEGORIES)
    periods = [args.period] if args.period else list(VALID_PERIODS)
    report.update(
        {
            "corridor_id": corridor,
            "requested_run_id": args.run_id,
            "categories": categories,
            "periods": periods,
        }
    )
    gap_report: dict[str, Any] = {}
    results = gap.compute_all_gaps(
        corridor,
        conn=args.db,
        run_id=args.run_id,
        categories=categories,
        periods=periods,
        rules_path=args.rules_path,
        speeds_path=args.speeds_path,
        output_dir=args.output_dir,
        pack_version=args.pack_version,
        report=gap_report,
    )
    report.update(gap_report)
    for key, collection in results.items():
        summary = collection["summary"]
        print(
            f"gaps: {key} median={summary['median_gap_min']} "
            f"worst={summary['worst_gap_min']} "
            f"km_with_gap={summary['km_with_gap']}/{summary['total_km']} "
            f"over10={summary['km_over_10']} over20={summary['km_over_20']} "
            f"over30={summary['km_over_30']}"
        )
    return 0


def _read_whatif_request(args: argparse.Namespace) -> dict[str, Any]:
    request: dict[str, Any] = {}
    if args.request:
        raw_value = args.request
        maybe_path = Path(raw_value)
        if maybe_path.exists() and maybe_path.is_file():
            text = maybe_path.read_text(encoding="utf-8")
        else:
            text = raw_value
        try:
            parsed = json.loads(text)
        except ValueError as exc:
            raise _CliFailure(f"--request is not valid JSON: {exc}") from exc
        if not isinstance(parsed, dict):
            raise _CliFailure("--request must be a JSON object")
        request.update(parsed)
    if args.corridor is not None:
        request.setdefault("corridor", args.corridor)
    if args.category is not None:
        request.setdefault("category", args.category)
    if args.period is not None:
        request.setdefault("period", args.period)
    if args.stabilise_min is not None:
        request.setdefault("stabilise_min", args.stabilise_min)
    if "corridor" not in request:
        request["corridor"] = _chosen_corridor(None)
    return request


def _run_whatif(args: argparse.Namespace, report: dict[str, Any] | None = None) -> int:
    report = report if report is not None else {}
    try:
        module = importlib.import_module("pipeline.whatif")
    except ImportError as exc:
        raise _CliFailure(f"cannot import whatif stage: {exc}") from exc
    run_whatif = getattr(module, "run_whatif", None)
    if callable(run_whatif):
        request = _read_whatif_request(args)
        changes = request.get("changes")
        category = request.get("category")
        period = request.get("period")
        report.update(
            {
                "corridor_id": request.get("corridor"),
                "category": category if isinstance(category, str) else None,
                "period": period if isinstance(period, str) else None,
                "stabilise_min": request.get("stabilise_min"),
                "include_geojson": bool(request.get("include_geojson", False)),
                "change_count": len(changes) if isinstance(changes, list) else 0,
            }
        )
        response = run_whatif(request, conn=args.db)
        if isinstance(response, dict):
            for key in ("base", "scenario", "delta"):
                value = response.get(key)
                if isinstance(value, dict):
                    report[key] = value
            if isinstance(response.get("geojson"), dict):
                features = response["geojson"].get("features")
                report["geojson_feature_count"] = (
                    len(features) if isinstance(features, list) else 0
                )
        report.setdefault("validation_failures", 0)
        report.setdefault("warnings", [])
        print(json.dumps(response, ensure_ascii=False, indent=2, sort_keys=True))
        return 0
    entry = getattr(module, "main", None)
    if callable(entry):
        try:
            result = entry()
        except NotImplementedError as exc:
            detail = str(exc) or "not implemented yet"
            raise _CliFailure(f"whatif stage is not available: {detail}") from exc
        return result if isinstance(result, int) else 0
    raise _CliFailure("whatif stage has no callable entry point")


def _run_pack(args: argparse.Namespace, report: dict[str, Any] | None = None) -> int:
    from . import pack

    report = report if report is not None else {}
    corridor = _chosen_corridor(args.corridor)
    report.update(
        {
            "corridor_id": corridor,
            "requested_run_id": args.run_id,
            "requested_version": args.version,
            "publish": bool(args.publish),
            "rollback_to": args.rollback,
        }
    )
    if args.rollback is not None:
        if args.version is not None or args.publish:
            raise _CliFailure("--rollback cannot be combined with --version or --publish")
        rollback_report: dict[str, Any] = {}
        manifest = pack.rollback(
            corridor,
            args.rollback,
            conn=args.db,
            output_dir=args.output_dir,
            report=rollback_report,
        )
        report.update(rollback_report)
        print(
            f"pack: rolled back {corridor} to {manifest['version']} "
            f"(sha256={manifest['sha256']}, size={manifest['size_bytes']})"
        )
        return 0
    build_report: dict[str, Any] = {}
    result = pack.build(
        corridor,
        conn=args.db,
        run_id=args.run_id,
        version=args.version,
        output_dir=args.output_dir,
        rules_path=args.rules_path,
        speeds_path=args.speeds_path,
        report=build_report,
    )
    report.update(build_report)
    print(
        f"pack: built {corridor} {result['version']} "
        f"(sha256={result['sha256']}, size={result['size_bytes']} bytes, "
        f"compressed={result['compressed_size_bytes']} bytes, "
        f"path={result['pack_path']})"
    )
    if result["pruning"]["difference_count"]:
        print(
            f"pack: candidate pruning comparison found "
            f"{result['pruning']['difference_count']} decision difference(s); "
            "see build report"
        )
    if args.publish:
        publish_report: dict[str, Any] = {}
        manifest = pack.publish(
            corridor,
            result["version"],
            conn=args.db,
            output_dir=args.output_dir,
            report=publish_report,
        )
        report["publish_result"] = publish_report
        report["published_version"] = manifest["version"]
        print(
            f"pack: published {manifest['version']} "
            f"(sha256={manifest['sha256']}, size={manifest['size_bytes']})"
        )
    return 0


def _emit_event(
    log_path: Path | None,
    stage: str,
    *,
    status: str,
    started_perf: float,
    report: dict[str, Any],
    error: BaseException | str | None = None,
    error_category: str | None = None,
) -> bool:
    """Append one sanitised command event; returns False on log write failure."""
    if log_path is None:
        return True
    details = dict(report)
    warnings = details.pop("warnings", [])
    if isinstance(warnings, str):
        warning_list = [warnings]
    elif isinstance(warnings, list):
        warning_list = [str(item) for item in warnings]
    else:
        warning_list = [str(item) for item in (warnings or ())]
    try:
        event = build_event(
            stage,
            status=status,
            duration_ms=(time.perf_counter() - started_perf) * 1000.0,
            details=details,
            warnings=warning_list,
            error=error,
            error_category=error_category,
        )
        append_event(log_path, event)
        return True
    except ObservabilityError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return False


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    argv = list(argv)
    if not argv:
        print(USAGE, file=sys.stderr)
        return 2
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        try:
            return int(exc.code)
        except (TypeError, ValueError):
            return 0
    if not args.command or args.command not in COMMANDS:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        log_path = configured_log_path(getattr(args, "log_file", None))
    except ObservabilityError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    started_perf = time.perf_counter()
    report: dict[str, Any] = {"command": args.command}
    try:
        if args.command in ("ingest", "corridor"):
            code = _run_m1(args.command, args)
        elif args.command == "route":
            code = _run_route(args, report)
        elif args.command == "gaps":
            code = _run_gaps(args, report)
        elif args.command == "pack":
            code = _run_pack(args, report)
        elif args.command == "whatif":
            code = _run_whatif(args, report)
        else:
            raise _CliFailure(f"unknown command: {args.command}")
    except KeyboardInterrupt as exc:
        print("error: interrupted", file=sys.stderr)
        _emit_event(
            log_path,
            args.command,
            status="failed",
            started_perf=started_perf,
            report=report,
            error=exc,
            error_category="interrupted",
        )
        return 130
    except (PipelineError, sqlite3.Error, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        _emit_event(
            log_path,
            args.command,
            status="failed",
            started_perf=started_perf,
            report=report,
            error=exc,
        )
        return 1
    except NotImplementedError as exc:
        message = str(exc) or "not implemented yet"
        print(f"error: {message}", file=sys.stderr)
        _emit_event(
            log_path,
            args.command,
            status="failed",
            started_perf=started_perf,
            report=report,
            error=exc,
            error_category="not_implemented",
        )
        return 1
    except Exception as exc:  # noqa: BLE001 - clear CLI failures, no traceback by default
        print(f"error: {exc}", file=sys.stderr)
        _emit_event(
            log_path,
            args.command,
            status="failed",
            started_perf=started_perf,
            report=report,
            error=exc,
            error_category="unexpected",
        )
        return 1
    if code == 0:
        if not _emit_event(
            log_path,
            args.command,
            status="ok",
            started_perf=started_perf,
            report=report,
        ):
            return 1
    else:
        _emit_event(
            log_path,
            args.command,
            status="failed",
            started_perf=started_perf,
            report=report,
            error=f"command exited with code {code}",
            error_category="exit",
        )
    return code


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
