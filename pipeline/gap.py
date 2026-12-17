"""Gap analysis engine and continuous worst-gap stretch detection (M2-05).

Planning metric (PRD section 12 / architecture 9.6)::

    emergency = nearest reachable hospital with is_emergency = 1
    suitable  = Red: nearest reachable designated Level 1 meeting required caps
                Yellow/Green: nearest reachable hospital in the preferred
                ownership/level group meeting required caps
    gap_min   = (t(suitable) - t(emergency)) / 60

Times are OSRM base seconds multiplied by the run's period speed assumption and
rounded half away from zero.  The base ``travel`` rows are never modified.
Null gaps mean "no suitable hospital" (or no emergency baseline) and are never
treated as zero.  A negative computed gap is inconsistent data and raises
``GapError`` rather than being silently clamped.

Direct versus staged planning scenarios (Red only, hypothetical planning
information -- not treatment instructions) use the existing stored matrices::

    direct_sec        = t(point -> Red L1 suitable)
    staged_sec_{30,120} = t(point -> stabilise L2/3)
                        + stabilise_min * 60   (fixed scenario duration)
                        + handover_sec         (config placeholder, default 0)
                        + t(stabilise -> L1)   (stored hospital_travel)

Only the two travel legs receive the day/night period multiplier; fixed
stabilise and handover assumptions are never multiplied.  The two schema
columns are filled only when configured in ``speeds.yaml`` and remain NULL
when no candidate/route exists or a scenario is not configured.
"""

from __future__ import annotations

import json
import math
import os
import secrets
import sqlite3
import statistics
import time
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from ._common import (
    DEFAULT_GAP_DIR,
    VALID_CAPABILITIES,
    VALID_CATEGORIES,
    VALID_DIRS,
    VALID_LEVELS,
    VALID_OWNERSHIPS,
    VALID_PERIODS,
    ConfigError,
    DataError,
    GapError,
    connection_scope,
    km_to_distance,
    load_corridor,
    load_demand_points,
    load_hospitals,
    load_rules,
    load_speeds_config,
    normalise_geojson_linestring,
    prepare_corridor_geometry,
    read_corridor_config,
    require_finite_number,
    require_positive_number,
    resolve_run,
    round_half_away,
    slice_polyline,
    utc_now,
    validate_demand_points,
)

GAP_PRECISION = 6


# ---------------------------------------------------------------------------
# Small validation helpers


def _require_category(value: Any, name: str = "category") -> str:
    if not isinstance(value, str) or value not in VALID_CATEGORIES:
        raise GapError(f"invalid {name}: {value!r} (expected red, yellow or green)")
    return value


def _require_period(value: Any, name: str = "period") -> str:
    if not isinstance(value, str) or value not in VALID_PERIODS:
        raise GapError(f"invalid {name}: {value!r} (expected day or night)")
    return value


def _require_int_like(value: Any, name: str, *, positive: bool = False) -> int:
    number = require_finite_number(value, name)
    if positive and number <= 0:
        raise GapError(f"{name} must be positive")
    if number < 0:
        raise GapError(f"{name} must be non-negative")
    if not float(number).is_integer():
        raise GapError(f"{name} must be whole seconds/metres")
    return int(number)


def _iso_date(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value:
        raise GapError(f"{name} is required")
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise GapError(f"{name} must be YYYY-MM-DD, got {value!r}") from exc
    return value


def _require_now(now: datetime | str | None) -> datetime:
    if now is None:
        return utc_now()
    if isinstance(now, str):
        try:
            parsed = datetime.fromisoformat(now)
        except ValueError as exc:
            raise GapError(f"invalid now timestamp: {now!r}") from exc
    elif isinstance(now, datetime):
        parsed = now
    else:
        raise GapError("now must be a datetime or ISO timestamp")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _ensure_complete_run(run: Mapping[str, Any]) -> None:
    notes = run.get("notes")
    if isinstance(notes, str) and notes.strip().startswith("{"):
        try:
            parsed = json.loads(notes)
        except ValueError as exc:
            raise GapError(f"run {run.get('id')} notes are invalid JSON") from exc
        if isinstance(parsed, dict) and parsed.get("complete") is False:
            raise GapError(f"run {run.get('id')} is incomplete")


def _validate_rule_caps_and_group(
    category: str, rules: Mapping[str, Any]
) -> dict[str, Any]:
    caps = rules.get("required_capabilities")
    if not isinstance(caps, dict):
        raise GapError("rules.required_capabilities must be an object")
    category_caps = caps.get(category)
    if not isinstance(category_caps, list):
        raise GapError(f"rules.required_capabilities.{category} must be a list")
    for capability in category_caps:
        if capability not in VALID_CAPABILITIES:
            raise GapError(f"unknown capability in rules: {capability!r}")

    destination = rules.get("destination")
    if not isinstance(destination, dict):
        raise GapError("rules.destination must be an object")
    spec = destination.get(category)
    if not isinstance(spec, dict):
        raise GapError(f"rules.destination.{category} must be an object")
    if category == "red":
        level = spec.get("definitive_level", 1)
        if isinstance(level, bool) or not isinstance(level, int) or level not in VALID_LEVELS:
            raise GapError("rules.destination.red.definitive_level must be 1, 2 or 3")
        stab_levels = spec.get("stabilise_levels", [])
        if not isinstance(stab_levels, list):
            raise GapError("rules.destination.red.stabilise_levels must be a list")
        for value in stab_levels:
            if isinstance(value, bool) or not isinstance(value, int) or value not in (2, 3):
                raise GapError("rules.destination.red.stabilise_levels must contain 2 or 3")
        return {
            "required_capabilities": list(category_caps),
            "definitive_level": level,
            "stabilise_levels": list(dict.fromkeys(stab_levels)),
        }
    prefer = spec.get("prefer")
    if not isinstance(prefer, dict):
        raise GapError(f"rules.destination.{category}.prefer must be an object")
    ownership = prefer.get("ownership")
    if ownership not in VALID_OWNERSHIPS:
        raise GapError(f"rules.destination.{category}.prefer.ownership is invalid")
    levels = prefer.get("levels")
    if not isinstance(levels, list) or not levels:
        raise GapError(f"rules.destination.{category}.prefer.levels must be a non-empty list")
    for value in levels:
        if isinstance(value, bool) or not isinstance(value, int) or value not in VALID_LEVELS:
            raise GapError(f"rules.destination.{category}.prefer.levels has invalid level")
    return {
        "required_capabilities": list(category_caps),
        "prefer_ownership": ownership,
        "prefer_levels": list(dict.fromkeys(levels)),
    }


def _meets_capabilities(hospital: Mapping[str, Any], caps: list[str]) -> bool:
    restored = hospital.get("restored_capabilities") or ()
    if isinstance(restored, (str, bytes)):
        raise GapError("restored_capabilities must be a sequence of capabilities")
    restored_set = set(restored)
    for capability in caps:
        if capability in restored_set:
            # What-if scenario overlay (A13): explicitly restored capability
            # satisfies the requirement without claiming real availability.
            continue
        if capability == "emergency":
            if not bool(hospital.get("is_emergency")):
                return False
        elif capability in ("surgery", "ct", "blood"):
            # Capability model A5/A13: no positive inventory is invented;
            # surgery/ct/blood are assumed for designated Level 1 hospitals.
            if hospital.get("level") != 1:
                return False
        else:
            raise GapError(f"unknown capability: {capability!r}")
    return True


def _apply_hospital_overrides(
    hospitals: list[dict[str, Any]],
    overrides: Mapping[str, Mapping[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Return copied hospitals with scenario-only overrides applied.

    Internal hook used by ``pipeline.whatif``.  Only ``level`` and
    ``restored_capabilities`` overlays are accepted; the database rows and
    original mappings are never modified.
    """
    if overrides is None:
        return hospitals
    if not isinstance(overrides, Mapping):
        raise GapError("hospital_overrides must be a mapping")
    by_id = {hospital["id"]: hospital for hospital in hospitals}
    unknown = sorted(set(overrides) - set(by_id))
    if unknown:
        raise GapError(f"unknown hospital override: {unknown[0]!r}")
    result: list[dict[str, Any]] = []
    for hospital in hospitals:
        copy_hospital = dict(hospital)
        override = overrides.get(hospital["id"])
        if override is not None:
            if not isinstance(override, Mapping):
                raise GapError(
                    f"override for hospital {hospital['id']} must be an object"
                )
            extra = set(override) - {"level", "restored_capabilities"}
            if extra:
                raise GapError(
                    f"unknown override fields for hospital {hospital['id']}: "
                    f"{', '.join(sorted(extra))}"
                )
            if "level" in override:
                level = override["level"]
                if isinstance(level, bool) or not isinstance(level, int) or level not in VALID_LEVELS:
                    raise GapError(
                        f"override level for hospital {hospital['id']} must be 1, 2 or 3"
                    )
                copy_hospital["level"] = level
            if "restored_capabilities" in override:
                raw_caps = override["restored_capabilities"]
                if isinstance(raw_caps, (str, bytes)) or not isinstance(raw_caps, (list, tuple, set, frozenset)):
                    raise GapError(
                        f"restored_capabilities for hospital {hospital['id']} must be a sequence"
                    )
                caps: list[str] = []
                for capability in raw_caps:
                    if not isinstance(capability, str) or capability not in VALID_CAPABILITIES:
                        raise GapError(
                            f"unknown capability override: {capability!r}"
                        )
                    if capability not in caps:
                        caps.append(capability)
                copy_hospital["restored_capabilities"] = tuple(sorted(caps))
        result.append(copy_hospital)
    return result


def _hospital_matches_category(
    hospital: Mapping[str, Any], category: str, spec: Mapping[str, Any]
) -> bool:
    if not _meets_capabilities(hospital, spec["required_capabilities"]):
        return False
    if category == "red":
        return hospital.get("level") == spec["definitive_level"]
    return (
        hospital.get("ownership") == spec["prefer_ownership"]
        and hospital.get("level") in spec["prefer_levels"]
    )


def _detect_synthetic(hospitals: list[Mapping[str, Any]]) -> bool:
    for hospital in hospitals:
        source = str(hospital.get("source_name") or "").lower()
        if "synthetic" in source:
            return True
    return False


def _route_seconds(row: tuple[Any, Any], name: str) -> tuple[int, int]:
    try:
        seconds = _require_int_like(row[0], f"{name} seconds")
        metres = _require_int_like(row[1], f"{name} metres")
    except DataError as exc:
        raise GapError(str(exc)) from exc
    return seconds, metres


def _load_travel(
    conn: sqlite3.Connection,
    run_id: str,
    point_ids: set[str],
    hospital_ids: set[str],
) -> dict[tuple[str, str], tuple[int, int]]:
    rows = conn.execute(
        "SELECT from_id, hospital_id, seconds, metres FROM travel WHERE run_id = ?",
        (run_id,),
    ).fetchall()
    travel: dict[tuple[str, str], tuple[int, int]] = {}
    for row in rows:
        point_id, hospital_id = row["from_id"], row["hospital_id"]
        if point_id not in point_ids:
            raise GapError(
                f"travel row for run {run_id} references point {point_id!r} "
                "outside the corridor"
            )
        if hospital_id not in hospital_ids:
            raise GapError(
                f"travel row for run {run_id} references unknown/gated-out "
                f"hospital {hospital_id!r}"
            )
        travel[(point_id, hospital_id)] = _route_seconds(
            (row["seconds"], row["metres"]), f"travel {point_id}->{hospital_id}"
        )
    return travel


def _load_hospital_travel(
    conn: sqlite3.Connection, run_id: str, hospital_ids: set[str]
) -> dict[tuple[str, str], tuple[int, int]]:
    rows = conn.execute(
        "SELECT from_hospital, to_hospital, seconds, metres "
        "FROM hospital_travel WHERE run_id = ?",
        (run_id,),
    ).fetchall()
    routes: dict[tuple[str, str], tuple[int, int]] = {}
    for row in rows:
        from_id, to_id = row["from_hospital"], row["to_hospital"]
        if from_id not in hospital_ids or to_id not in hospital_ids:
            raise GapError(
                f"hospital_travel row for run {run_id} references unknown/gated-out "
                f"hospital ({from_id!r}->{to_id!r})"
            )
        routes[(from_id, to_id)] = _route_seconds(
            (row["seconds"], row["metres"]), f"hospital_travel {from_id}->{to_id}"
        )
    return routes


# ---------------------------------------------------------------------------
# Segment and feature helpers


def _segment_geometry(
    corridor: Mapping[str, Any],
    coords: list[tuple[float, float]],
    cumulative: list[float],
    total_m: float,
    km: float,
    direction: str,
) -> tuple[list[list[float]] | None, float]:
    """Return a clipped line geometry (lon-first) and km length for a point.

    F points represent [km, km+1]; R points represent [km, km-1].  Segments
    are clipped to corridor bounds.  Endpoint points that add no km return
    ``(None, 0.0)`` and are not emitted as features.
    """
    if direction == "F":
        end_km = min(float(corridor["km_max"]), km + 1.0)
    elif direction == "R":
        end_km = max(float(corridor["km_min"]), km - 1.0)
    else:
        raise GapError(f"invalid direction: {direction!r}")
    length_km = abs(end_km - km)
    if length_km <= 1e-9:
        return None, 0.0
    start_m = km_to_distance(km, corridor, total_m)
    end_m = km_to_distance(end_km, corridor, total_m)
    sliced = slice_polyline(coords, cumulative, start_m, end_m)
    coordinates = [[round(lon, 7), round(lat, 7)] for lon, lat in sliced]
    return coordinates, length_km


def _adjusted(base_seconds: int, multiplier: float) -> int:
    return round_half_away(base_seconds * multiplier)


def _best_candidate(
    point_id: str,
    travel: Mapping[tuple[str, str], tuple[int, int]],
    adjusted_leg: Any,
    eligible_hospitals: list[dict[str, Any]],
) -> tuple[int, int, str] | None:
    best: tuple[int, int, str] | None = None
    for hospital in eligible_hospitals:
        route = travel.get((point_id, hospital["id"]))
        if route is None:
            continue
        seconds = adjusted_leg(route[0])
        candidate = (seconds, route[1], hospital["id"])
        if best is None or candidate < best:
            best = candidate
    return best


def _best_staged_base_seconds(
    point_id: str,
    stabs: list[dict[str, Any]],
    l1_targets: list[dict[str, Any]],
    travel: Mapping[tuple[str, str], tuple[int, int]],
    hospital_travel: Mapping[tuple[str, str], tuple[int, int]],
    adjusted_leg: Any,
) -> int | None:
    """Return min adjusted travel-leg seconds for a staged plan, or None.

    Fixed stabilise/hand-over durations are scenario constants added by the
    caller; the leg minimum is identical for every configured scenario.
    """
    best: tuple[int, str, str] | None = None
    for stab in stabs:
        leg1 = travel.get((point_id, stab["id"]))
        if leg1 is None:
            continue
        leg1_adj = adjusted_leg(leg1[0])
        for l1 in l1_targets:
            if stab["id"] == l1["id"]:
                continue
            leg2 = hospital_travel.get((stab["id"], l1["id"]))
            if leg2 is None:
                continue
            leg2_adj = adjusted_leg(leg2[0])
            candidate = (leg1_adj + leg2_adj, stab["id"], l1["id"])
            if best is None or candidate < best:
                best = candidate
    return None if best is None else best[0]


# ---------------------------------------------------------------------------
# Main gap computation


def compute_gaps(
    category: str,
    period: str,
    conn: sqlite3.Connection | str | os.PathLike[str] | None = None,
    corridor_id: str | None = None,
    run_id: str | None = None,
    *,
    rules_path: str | os.PathLike[str] | None = None,
    speeds_path: str | os.PathLike[str] | None = None,
    output_dir: str | os.PathLike[str] | None = None,
    write_db: bool = True,
    write_file: bool = True,
    pack_version: str | None = None,
    synthetic: bool | None = None,
    now: datetime | str | None = None,
    hospital_overrides: Mapping[str, Mapping[str, Any]] | None = None,
    report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute one category/period gap collection, store DB rows and GeoJSON.

    Returns the contract-shaped ``GapCollection`` mapping.  DB rows are
    replaced idempotently for ``(run_id, category, period)`` inside one
    transaction.  Output goes to ``data/out/gaps/{corridor}/{category}_{period}.geojson``
    unless ``write_file`` is false or ``output_dir`` overrides the root.

    When ``report`` is provided it is filled with safe observability details
    (timings, counts, versions, warnings) and never changes the returned
    contract mapping.
    """
    started_perf = time.perf_counter()
    category = _require_category(category)
    period = _require_period(period)
    _require_now(now)
    if corridor_id is not None and not isinstance(corridor_id, str):
        raise GapError("corridor_id must be a string")
    if corridor_id is None and run_id is None:
        corridor_id = os.getenv("VITE_CORRIDOR_ID") or str(
            read_corridor_config().get("id") or "corridor-x"
        )

    with connection_scope(conn, require_exists=True) as con:
        try:
            run = resolve_run(con, corridor_id=corridor_id, run_id=run_id)
        except DataError as exc:
            raise GapError(str(exc)) from exc
        _ensure_complete_run(run)
        resolved_corridor = str(run["corridor_id"])
        corridor = load_corridor(con, resolved_corridor)
        points = load_demand_points(con, resolved_corridor)
        try:
            validate_demand_points(points, corridor)
        except DataError as exc:
            raise GapError(str(exc)) from exc

        rules_version = run.get("rules_version")
        if not isinstance(rules_version, str) or not rules_version:
            raise GapError(f"run {run['id']} has no rules_version")
        try:
            rules = load_rules(con, rules_version, config_path=rules_path)
        except (ConfigError, DataError) as exc:
            raise GapError(str(exc)) from exc
        spec = _validate_rule_caps_and_group(category, rules)
        red_spec = (
            _validate_rule_caps_and_group("red", rules) if category == "red" else None
        )

        osm_date = _iso_date(run.get("osm_date"), f"run {run['id']} osm_date")
        try:
            speed_day = require_positive_number(run.get("speed_day"), "run.speed_day")
            speed_night = require_positive_number(
                run.get("speed_night"), "run.speed_night"
            )
        except DataError as exc:
            raise GapError(str(exc)) from exc
        try:
            speeds_config = load_speeds_config(speeds_path)
        except (ConfigError, DataError) as exc:
            raise GapError(str(exc)) from exc
        multiplier = speed_day if period == "day" else speed_night
        stabilise_scenarios = [int(v) for v in speeds_config["stabilise_scenarios_min"]]
        if sorted(stabilise_scenarios) != stabilise_scenarios:
            stabilise_scenarios = sorted(stabilise_scenarios)
        handover_sec = round_half_away(float(speeds_config["handover_min"]) * 60.0)

        try:
            hospitals = load_hospitals(con, gated=True)
        except DataError as exc:
            raise GapError(str(exc)) from exc
        hospitals = _apply_hospital_overrides(hospitals, hospital_overrides)
        hospital_by_id = {hospital["id"]: hospital for hospital in hospitals}
        hospital_ids = set(hospital_by_id)
        point_ids = {point["id"] for point in points}
        travel = _load_travel(con, str(run["id"]), point_ids, hospital_ids)
        hospital_travel = _load_hospital_travel(con, str(run["id"]), hospital_ids)

        geometry_coords = normalise_geojson_linestring(corridor["geojson_text"])
        try:
            oriented_coords, cumulative, total_m = prepare_corridor_geometry(
                geometry_coords, points
            )
        except DataError as exc:
            raise GapError(str(exc)) from exc

        if pack_version is None:
            pack_row = con.execute(
                "SELECT version FROM pack_release WHERE corridor_id = ? AND run_id = ? "
                "ORDER BY is_current DESC, built_at DESC, id DESC LIMIT 1",
                (resolved_corridor, str(run["id"])),
            ).fetchone()
            if pack_row is None:
                pack_row = con.execute(
                    "SELECT version FROM pack_release WHERE corridor_id = ? "
                    "ORDER BY is_current DESC, built_at DESC, id DESC LIMIT 1",
                    (resolved_corridor,),
                ).fetchone()
            if pack_row is None:
                raise GapError(
                    f"no pack release exists for corridor {resolved_corridor}; "
                    "pass an explicit pack_version so gap metadata is not invented"
                )
            pack_version = str(pack_row["version"])
        if not isinstance(pack_version, str) or not pack_version:
            raise GapError("pack_version must be a non-empty string")
        if synthetic is None:
            synthetic = _detect_synthetic(hospitals)
        if not isinstance(synthetic, bool):
            raise GapError("synthetic must be a boolean")

        staged_scenarios = []
        for scenario in stabilise_scenarios:
            if scenario in (30, 120):
                staged_scenarios.append(scenario)
        # Keep the schema's two scenario columns explicit even if config is
        # edited; missing scenarios remain NULL.

        ordered_points = sorted(
            points,
            key=lambda p: (0 if p["dir"] == "F" else 1, float(p["km"]), p["id"]),
        )
        # Eligibility, staged destination lists and adjusted-leg values do
        # not depend on the demand point; compute them once per call.
        emergency_hospitals = [
            h for h in hospitals if _meets_capabilities(h, ["emergency"])
        ]
        suitable_hospitals = [
            h for h in hospitals if _hospital_matches_category(h, category, spec)
        ]
        stabs: list[dict[str, Any]] = []
        l1_targets: list[dict[str, Any]] = []
        if category == "red" and red_spec is not None:
            stab_set = set(red_spec["stabilise_levels"])
            definitive_level = red_spec["definitive_level"]
            stabs = [h for h in hospitals if h.get("level") in stab_set]
            l1_targets = [
                h
                for h in hospitals
                if h.get("level") == definitive_level
                and _meets_capabilities(h, red_spec["required_capabilities"])
            ]
        adjusted_cache: dict[int, int] = {}

        def adjusted_leg(base_seconds: int) -> int:
            cached = adjusted_cache.get(base_seconds)
            if cached is None:
                cached = _adjusted(base_seconds, multiplier)
                adjusted_cache[base_seconds] = cached
            return cached

        features: list[dict[str, Any]] = []
        db_rows: list[tuple[Any, ...]] = []
        raw_gaps: list[tuple[float, float]] = []
        total_km = 0.0

        for point in ordered_points:
            point_id = point["id"]
            emergency = _best_candidate(
                point_id, travel, adjusted_leg, emergency_hospitals
            )
            suitable = _best_candidate(
                point_id, travel, adjusted_leg, suitable_hospitals
            )
            emergency_id = emergency[2] if emergency else None
            emergency_sec = emergency[0] if emergency else None
            suitable_id = suitable[2] if suitable else None
            suitable_sec = suitable[0] if suitable else None

            gap_raw: float | None = None
            if emergency is not None and suitable is not None:
                if suitable[0] < emergency[0]:
                    raise GapError(
                        f"negative gap for {point_id} {category} {period}: "
                        f"suitable {suitable[2]} ({suitable[0]}s) is faster than "
                        f"emergency {emergency[2]} ({emergency[0]}s); refusing to clamp"
                    )
                gap_raw = (suitable[0] - emergency[0]) / 60.0
            gap_value = None if gap_raw is None else round(gap_raw, GAP_PRECISION)

            direct_sec: int | None = None
            staged_sec_30: int | None = None
            staged_sec_120: int | None = None
            if category == "red" and red_spec is not None:
                if suitable is not None:
                    direct_sec = suitable[0]
                staged_base = _best_staged_base_seconds(
                    point_id,
                    stabs,
                    l1_targets,
                    travel,
                    hospital_travel,
                    adjusted_leg,
                )
                for scenario in staged_scenarios:
                    value = (
                        None
                        if staged_base is None
                        else staged_base + scenario * 60 + handover_sec
                    )
                    if scenario == 30:
                        staged_sec_30 = value
                    elif scenario == 120:
                        staged_sec_120 = value

            db_rows.append(
                (
                    str(run["id"]),
                    point_id,
                    category,
                    period,
                    emergency_id,
                    emergency_sec,
                    suitable_id,
                    suitable_sec,
                    gap_value,
                    direct_sec,
                    staged_sec_30,
                    staged_sec_120,
                )
            )

            coordinates, length_km = _segment_geometry(
                corridor,
                oriented_coords,
                cumulative,
                total_m,
                float(point["km"]),
                point["dir"],
            )
            if coordinates is None:
                # Endpoint demand point adds no road km; DB row is still
                # computed above for lookup, but no zero-length feature is
                # emitted or counted in distance summaries.
                continue
            total_km += length_km
            if gap_raw is not None:
                raw_gaps.append((gap_raw, length_km))
            props = {
                "point_id": point_id,
                "km": float(point["km"]),
                "dir": point["dir"],
                "category": category,
                "period": period,
                "gap_min": gap_value,
                "emergency_id": emergency_id,
                "emergency_min": (
                    None if emergency_sec is None else round(emergency_sec / 60.0, GAP_PRECISION)
                ),
                "suitable_id": suitable_id,
                "suitable_min": (
                    None if suitable_sec is None else round(suitable_sec / 60.0, GAP_PRECISION)
                ),
                "black_spot": point.get("black_spot"),
            }
            features.append(
                {
                    "type": "Feature",
                    "geometry": {"type": "LineString", "coordinates": coordinates},
                    "properties": props,
                }
            )

        if raw_gaps:
            gap_values = [gap for gap, _length in raw_gaps]
            median_gap: float | None = round(
                float(statistics.median(gap_values)), GAP_PRECISION
            )
            worst_gap: float | None = round(float(max(gap_values)), GAP_PRECISION)
        else:
            median_gap = None
            worst_gap = None

        def _km_where(predicate: Any) -> float:
            return round(
                sum(length for gap, length in raw_gaps if predicate(gap)),
                GAP_PRECISION,
            )

        summary = {
            "corridor": resolved_corridor,
            "category": category,
            "period": period,
            "total_km": round(total_km, GAP_PRECISION),
            "km_with_gap": _km_where(lambda gap: gap > 0.0),
            "median_gap_min": median_gap,
            "worst_gap_min": worst_gap,
            "km_over_10": _km_where(lambda gap: gap > 10.0),
            "km_over_20": _km_where(lambda gap: gap > 20.0),
            "km_over_30": _km_where(lambda gap: gap > 30.0),
        }
        meta = {
            "run_id": str(run["id"]),
            "pack_version": pack_version,
            "rules_version": rules_version,
            "osm_date": osm_date,
            "synthetic": synthetic,
            "assumptions": {
                "speed_day": speed_day,
                "speed_night": speed_night,
                "stabilise_min": stabilise_scenarios,
            },
        }
        collection = {
            "type": "FeatureCollection",
            "summary": summary,
            "meta": meta,
            "features": features,
        }

        if write_db:
            try:
                with con:
                    con.execute(
                        "DELETE FROM gap_result WHERE run_id = ? AND category = ? "
                        "AND period = ?",
                        (str(run["id"]), category, period),
                    )
                    con.executemany(
                        "INSERT INTO gap_result "
                        "(run_id, demand_point_id, category, period, emergency_id, "
                        "emergency_sec, suitable_id, suitable_sec, gap_min, direct_sec, "
                        "staged_sec_30, staged_sec_120) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        db_rows,
                    )
            except sqlite3.Error as exc:
                raise GapError(f"cannot store gap_result rows: {exc}") from exc

        if write_file:
            base_dir = Path(output_dir) if output_dir is not None else DEFAULT_GAP_DIR
            target = base_dir / resolved_corridor / f"{category}_{period}.geojson"
            _write_json_atomic(target, collection)

        if report is not None:
            unknown_gaps = sum(
                1 for feature in features if feature["properties"]["gap_min"] is None
            )
            warnings: list[str] = []
            if unknown_gaps:
                warnings.append(
                    f"{unknown_gaps} feature(s) have no computable gap "
                    "(missing emergency or suitable destination)"
                )
            if speed_day == 1.0 and speed_night == 1.0:
                warnings.append(
                    "day/night speed multipliers are placeholder values (1.0); "
                    "calibration is pending M1 road-leg data"
                )
            report.update(
                {
                    "run_id": str(run["id"]),
                    "corridor_id": resolved_corridor,
                    "category": category,
                    "period": period,
                    "rules_version": rules_version,
                    "pack_version": pack_version,
                    "osm_date": osm_date,
                    "synthetic": synthetic,
                    "speed_day": speed_day,
                    "speed_night": speed_night,
                    "assumptions": meta["assumptions"],
                    "feature_count": len(features),
                    "gap_feature_count": sum(
                        1 for feature in features if feature["properties"]["gap_min"] is not None
                    ),
                    "unknown_gap_feature_count": unknown_gaps,
                    "feature_rows_computed": len(db_rows),
                    "db_rows_written": len(db_rows) if write_db else 0,
                    "geojson_written": bool(write_file),
                    "duration_ms": round(
                        (time.perf_counter() - started_perf) * 1000.0, 3
                    ),
                    "validation_failures": 0,
                    "warnings": warnings,
                }
            )
        return collection


def _write_json_atomic(target: Path, payload: Mapping[str, Any]) -> None:
    try:
        text = json.dumps(
            payload, ensure_ascii=False, indent=2, allow_nan=False
        ) + "\n"
        data = text.encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise GapError(f"cannot serialise gap output: {exc}") from exc
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.tmp-{secrets.token_hex(6)}")
    try:
        with open(temp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, target)
    except OSError as exc:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise GapError(f"cannot write gap output {target}: {exc}") from exc


def compute_all_gaps(
    corridor_id: str | None = None,
    *,
    conn: sqlite3.Connection | str | os.PathLike[str] | None = None,
    run_id: str | None = None,
    categories: list[str] | tuple[str, ...] = VALID_CATEGORIES,
    periods: list[str] | tuple[str, ...] = VALID_PERIODS,
    rules_path: str | os.PathLike[str] | None = None,
    speeds_path: str | os.PathLike[str] | None = None,
    output_dir: str | os.PathLike[str] | None = None,
    write_db: bool = True,
    write_file: bool = True,
    pack_version: str | None = None,
    synthetic: bool | None = None,
    now: datetime | str | None = None,
    report: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Compute all requested category/period combinations against one run.

    The run is resolved once so results for different categories/periods can
    never mix rows from different routing runs.  When ``report`` is provided
    it is filled with combined safe observability details.
    """
    started_perf = time.perf_counter()
    cat_list = [_require_category(value) for value in categories]
    per_list = [_require_period(value) for value in periods]
    if not cat_list:
        raise GapError("at least one category is required")
    if not per_list:
        raise GapError("at least one period is required")
    if corridor_id is None and run_id is None:
        corridor_id = os.getenv("VITE_CORRIDOR_ID") or str(
            read_corridor_config().get("id") or "corridor-x"
        )
    results: dict[str, dict[str, Any]] = {}
    item_reports: dict[str, dict[str, Any]] = {}
    with connection_scope(conn, require_exists=True) as con:
        try:
            run = resolve_run(con, corridor_id=corridor_id, run_id=run_id)
        except DataError as exc:
            raise GapError(str(exc)) from exc
        _ensure_complete_run(run)
        selected_run_id = str(run["id"])
        for category in cat_list:
            for period in per_list:
                key = f"{category}_{period}"
                item_report: dict[str, Any] = {}
                results[key] = compute_gaps(
                    category,
                    period,
                    con,
                    corridor_id=str(run["corridor_id"]),
                    run_id=selected_run_id,
                    rules_path=rules_path,
                    speeds_path=speeds_path,
                    output_dir=output_dir,
                    write_db=write_db,
                    write_file=write_file,
                    pack_version=pack_version,
                    synthetic=synthetic,
                    now=now,
                    report=item_report,
                )
                item_reports[key] = item_report
    if report is not None:
        first = next(iter(item_reports.values()), {})
        warnings: list[str] = []
        for item in item_reports.values():
            for warning in item.get("warnings", ()):
                if warning not in warnings:
                    warnings.append(warning)
        combinations = {
            key: {
                field: item.get(field)
                for field in (
                    "run_id",
                    "rules_version",
                    "pack_version",
                    "osm_date",
                    "category",
                    "period",
                    "synthetic",
                    "speed_day",
                    "speed_night",
                    "feature_count",
                    "gap_feature_count",
                    "unknown_gap_feature_count",
                    "db_rows_written",
                    "geojson_written",
                    "duration_ms",
                )
            }
            for key, item in item_reports.items()
        }
        report.update(
            {
                "run_id": first.get("run_id"),
                "corridor_id": first.get("corridor_id"),
                "rules_version": first.get("rules_version"),
                "pack_version": first.get("pack_version"),
                "osm_date": first.get("osm_date"),
                "synthetic": first.get("synthetic"),
                "combination_count": len(item_reports),
                "feature_count": sum(
                    int(item.get("feature_count", 0))
                    for item in item_reports.values()
                ),
                "gap_feature_count": sum(
                    int(item.get("gap_feature_count", 0))
                    for item in item_reports.values()
                ),
                "unknown_gap_feature_count": sum(
                    int(item.get("unknown_gap_feature_count", 0))
                    for item in item_reports.values()
                ),
                "db_rows_written": sum(
                    int(item.get("db_rows_written", 0))
                    for item in item_reports.values()
                ),
                "geojson_files_written": sum(
                    1 for item in item_reports.values() if item.get("geojson_written")
                ),
                "combinations": combinations,
                "duration_ms": round(
                    (time.perf_counter() - started_perf) * 1000.0, 3
                ),
                "validation_failures": 0,
                "warnings": warnings,
            }
        )
    return results


# ---------------------------------------------------------------------------
# Stretches (Task 8)


def stretches(
    collection: Mapping[str, Any] | str | os.PathLike[str],
    min_gap: float,
) -> list[dict[str, Any]]:
    """Return contiguous per-direction stretches with ``gap_min >= min_gap``.

    Qualifying 1 km segments are grouped by direction and merged only when
    their intervals touch (a missing or non-qualifying kilometre or a null gap
    breaks a stretch).  Stretches are sorted by maximum gap descending, then
    direction and kilometre for deterministic ties.
    """
    if isinstance(collection, (str, os.PathLike)):
        try:
            parsed = json.loads(Path(collection).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise GapError(f"cannot read gap collection: {exc}") from exc
    else:
        parsed = collection
    if not isinstance(parsed, Mapping):
        raise GapError("gap collection must be a JSON object")
    if not isinstance(parsed.get("features"), list):
        raise GapError("gap collection must have a features list")
    if isinstance(min_gap, bool) or not isinstance(min_gap, (int, float)):
        raise GapError("min_gap must be a finite number")
    threshold = float(min_gap)
    if not math.isfinite(threshold) or threshold < 0:
        raise GapError("min_gap must be a non-negative finite number")

    # key (dir, km) -> gap; conservative dedupe takes maximum gap for
    # conflicting duplicate segments and ignores exact repeats.
    segments: dict[tuple[str, float], float] = {}
    for index, feature in enumerate(parsed["features"]):
        if not isinstance(feature, Mapping):
            raise GapError(f"feature {index} must be an object")
        props = feature.get("properties")
        if not isinstance(props, Mapping):
            raise GapError(f"feature {index} is missing properties")
        direction = props.get("dir")
        if direction not in VALID_DIRS:
            raise GapError(f"feature {index} has invalid direction {direction!r}")
        km_value = props.get("km")
        if isinstance(km_value, bool) or not isinstance(km_value, (int, float)):
            raise GapError(f"feature {index} has invalid km")
        km = float(km_value)
        if not math.isfinite(km):
            raise GapError(f"feature {index} has non-finite km")
        gap_value = props.get("gap_min")
        if gap_value is None:
            continue
        if isinstance(gap_value, bool) or not isinstance(gap_value, (int, float)):
            raise GapError(f"feature {index} has invalid gap_min")
        gap = float(gap_value)
        if not math.isfinite(gap):
            raise GapError(f"feature {index} has non-finite gap_min")
        if gap < 0:
            raise GapError(f"feature {index} has negative gap_min {gap}")
        if gap < threshold:
            continue
        key = (direction, km)
        if key not in segments or gap > segments[key]:
            segments[key] = gap

    stretches_out: list[dict[str, Any]] = []
    for direction in VALID_DIRS:
        # Each segment is one kilometre: F k -> [k, k+1], R k -> [k-1, k].
        items: list[tuple[float, float, float]] = []
        for (seg_dir, km), gap in segments.items():
            if seg_dir != direction:
                continue
            if direction == "F":
                low, high = km, km + 1.0
            else:
                low, high = km - 1.0, km
            items.append((low, high, gap))
        items.sort(key=lambda item: (item[0], item[1]))
        current: list[tuple[float, float, float]] = []
        current_high = 0.0
        for low, high, gap in items:
            if not current:
                current = [(low, high, gap)]
                current_high = high
                continue
            if abs(low - current_high) <= 1e-9:
                current.append((low, high, gap))
                current_high = max(current_high, high)
            else:
                stretches_out.append(_make_stretch(direction, current))
                current = [(low, high, gap)]
                current_high = high
        if current:
            stretches_out.append(_make_stretch(direction, current))

    stretches_out.sort(
        key=lambda item: (
            -float(item["max_gap_min"]),
            0 if item["dir"] == "F" else 1,
            float(item["km_from"]),
            float(item["km_to"]),
        )
    )
    return stretches_out


def _make_stretch(direction: str, items: list[tuple[float, float, float]]) -> dict[str, Any]:
    km_from = min(item[0] for item in items)
    km_to = max(item[1] for item in items)
    gaps = [item[2] for item in items]
    return {
        "dir": direction,
        "km_from": round(km_from, GAP_PRECISION),
        "km_to": round(km_to, GAP_PRECISION),
        "length_km": round(km_to - km_from, GAP_PRECISION),
        "max_gap_min": round(max(gaps), GAP_PRECISION),
        "mean_gap_min": round(sum(gaps) / len(gaps), GAP_PRECISION),
    }


def main() -> int:  # pragma: no cover - thin CLI entry point
    from .cli import main as cli_main

    return cli_main(["gaps"])
