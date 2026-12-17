"""What-if scenario simulation on stored routing matrices (M2-07, Task 12).

The simulation is deliberately pure with respect to persistent data:

* It reuses the stored ``travel`` and ``hospital_travel`` rows for one run.
  OSRM is never called.
* Changes (``set_level`` and ``restore_capability``) are applied only to an
  in-memory copy of the gated hospital snapshot.  Baseline database rows and
  input mappings are never modified.
* Gap results are recomputed with ``compute_gaps(write_db=False,
  write_file=False)`` so neither ``gap_result`` nor GeoJSON files change.

Capability overlay policy (A13): baseline emergency capability is
``is_emergency = 1``; ``surgery``/``ct``/``blood`` are assumed for designated
Level 1 hospitals only.  ``restore_capability`` adds a scenario-only overlay
for that hospital; it never asserts real-world availability.
"""

from __future__ import annotations

import copy
import math
import sqlite3
from collections.abc import Mapping, Sequence
from typing import Any

from ._common import (
    VALID_CAPABILITIES,
    VALID_CATEGORIES,
    VALID_LEVELS,
    VALID_PERIODS,
    DataError,
    GapError,
    WhatIfError,
    connection_scope,
    load_corridor,
    load_demand_points,
    load_hospitals,
    resolve_run,
)

DELTA_PRECISION = 6
CHANGE_KEYS = frozenset({"hospital_id", "set_level", "restore_capability"})
REQUEST_KEYS = frozenset(
    {"corridor", "category", "period", "stabilise_min", "changes", "include_geojson"}
)
VALID_STABILISE_SCENARIOS = (30, 120)


def _is_number(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
    )


def _normalise_hospital_map(
    hospitals: Mapping[str, Mapping[str, Any]]
    | Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Return a deep-copied ``id -> hospital`` mapping without mutating input."""
    result: dict[str, dict[str, Any]] = {}
    if isinstance(hospitals, Mapping):
        entries: Sequence[tuple[Any, Any]] = list(hospitals.items())
    elif isinstance(hospitals, Sequence) and not isinstance(hospitals, (str, bytes)):
        entries = [(None, item) for item in hospitals]
    else:
        raise WhatIfError("hospitals must be a mapping or sequence of objects")
    for key, item in entries:
        if not isinstance(item, Mapping):
            raise WhatIfError(f"hospital entry {key!r} must be an object")
        hospital_id = item.get("id", key)
        if not isinstance(hospital_id, str) or not hospital_id:
            raise WhatIfError("every hospital must have a non-empty string id")
        if key is not None and key != hospital_id:
            raise WhatIfError(
                f"hospital mapping key {key!r} does not match hospital id {hospital_id!r}"
            )
        if hospital_id in result:
            raise WhatIfError(f"duplicate hospital id {hospital_id!r}")
        record = copy.deepcopy(dict(item))
        record["id"] = hospital_id
        result[hospital_id] = record
    return result


def _normalise_changes(
    changes: Any,
) -> dict[str, dict[str, Any]]:
    """Validate changes, deduplicating exact repeats and rejecting conflicts.

    Contradictory changes are two different ``set_level`` values for the same
    hospital.  Several ``restore_capability`` operations for one hospital are
    combined; exact duplicates are idempotent.
    """
    if isinstance(changes, (str, bytes)) or not isinstance(changes, Sequence):
        raise WhatIfError("changes must be a list")
    operations: dict[str, dict[str, Any]] = {}
    for index, change in enumerate(changes):
        if not isinstance(change, Mapping):
            raise WhatIfError(f"changes[{index}] must be an object")
        extra = set(change) - CHANGE_KEYS
        if extra:
            raise WhatIfError(
                f"changes[{index}] has unknown field(s): {', '.join(sorted(extra))}"
            )
        hospital_id = change.get("hospital_id")
        if not isinstance(hospital_id, str) or not hospital_id.strip():
            raise WhatIfError(
                f"changes[{index}].hospital_id must be a non-empty string"
            )
        has_level = "set_level" in change
        has_capability = "restore_capability" in change
        if not has_level and not has_capability:
            raise WhatIfError(
                f"changes[{index}] must specify set_level or restore_capability"
            )
        entry = operations.setdefault(
            hospital_id, {"set_level": None, "restore_capability": set()}
        )
        if has_level:
            level = change["set_level"]
            if (
                isinstance(level, bool)
                or not isinstance(level, int)
                or level not in VALID_LEVELS
            ):
                raise WhatIfError(
                    f"changes[{index}].set_level must be 1, 2 or 3"
                )
            if entry["set_level"] is not None and entry["set_level"] != level:
                raise WhatIfError(
                    f"contradictory set_level values for hospital {hospital_id!r}"
                )
            entry["set_level"] = level
        if has_capability:
            capability = change["restore_capability"]
            if not isinstance(capability, str) or capability not in VALID_CAPABILITIES:
                raise WhatIfError(
                    f"changes[{index}].restore_capability must be one of "
                    f"{', '.join(VALID_CAPABILITIES)}"
                )
            entry["restore_capability"].add(capability)
    return operations


def apply(
    changes: Sequence[Mapping[str, Any]],
    hospitals: Mapping[str, Mapping[str, Any]]
    | Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Return an isolated scenario copy of ``hospitals`` with changes applied.

    The input hospitals are never modified.  ``set_level`` replaces the
    scenario hospital level.  ``restore_capability`` records a sorted tuple of
    scenario-only restored capabilities.  Unknown hospitals and invalid or
    contradictory changes raise :class:`WhatIfError`.
    """
    scenario = _normalise_hospital_map(hospitals)
    operations = _normalise_changes(changes)
    for hospital_id, operation in operations.items():
        if hospital_id not in scenario:
            raise WhatIfError(f"unknown hospital: {hospital_id!r}")
        record = scenario[hospital_id]
        if operation["set_level"] is not None:
            record["level"] = operation["set_level"]
        if operation["restore_capability"]:
            restored = set(record.get("restored_capabilities") or ())
            restored.update(operation["restore_capability"])
            record["restored_capabilities"] = tuple(sorted(restored))
    return scenario


def _scenario_overrides(
    base_hospitals: Mapping[str, Mapping[str, Any]],
    scenario_hospitals: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Return only the gap-engine overrides that differ from baseline."""
    overrides: dict[str, dict[str, Any]] = {}
    for hospital_id, scenario in scenario_hospitals.items():
        base = base_hospitals[hospital_id]
        override: dict[str, Any] = {}
        if scenario.get("level") != base.get("level"):
            override["level"] = scenario.get("level")
        restored = scenario.get("restored_capabilities")
        if restored:
            override["restored_capabilities"] = tuple(sorted(set(restored)))
        if override:
            overrides[hospital_id] = override
    return overrides


def _segment_lengths(
    corridor: Mapping[str, Any], points: Sequence[Mapping[str, Any]]
) -> dict[str, float]:
    """Return the emitted segment length in km for each demand point."""
    lengths: dict[str, float] = {}
    for point in points:
        km = float(point["km"])
        direction = point.get("dir", point.get("direction"))
        if direction == "F":
            end_km = min(float(corridor["km_max"]), km + 1.0)
        elif direction == "R":
            end_km = max(float(corridor["km_min"]), km - 1.0)
        else:
            raise WhatIfError(f"invalid direction for point {point.get('id')!r}")
        lengths[str(point["id"])] = abs(end_km - km)
    return lengths


def _summary_values(collection: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    if not isinstance(collection, Mapping):
        raise WhatIfError(f"{name} must be a gap collection object")
    summary = collection.get("summary")
    if not isinstance(summary, Mapping):
        raise WhatIfError(f"{name} is missing a summary object")
    return summary


def _summary_gap_delta(
    base_summary: Mapping[str, Any],
    scenario_summary: Mapping[str, Any],
    field: str,
) -> float | None:
    for summary, name in ((base_summary, "base"), (scenario_summary, "scenario")):
        if field not in summary:
            raise WhatIfError(f"{name} summary is missing {field}")
    base_value = base_summary[field]
    scenario_value = scenario_summary[field]
    if base_value is None or scenario_value is None:
        # No honest numeric delta exists when one side is unknown: never
        # treat an unknown/non-calculable gap as zero.
        return None
    if not _is_number(base_value) or not _is_number(scenario_value):
        raise WhatIfError(f"{field} values must be finite numbers or null")
    return round(float(scenario_value) - float(base_value), DELTA_PRECISION)


def _feature_gaps(
    collection: Mapping[str, Any], name: str
) -> dict[str, float | None]:
    if not isinstance(collection, Mapping):
        raise WhatIfError(f"{name} must be a gap collection object")
    features = collection.get("features")
    if not isinstance(features, list):
        raise WhatIfError(f"{name} is missing a features list")
    gaps: dict[str, float | None] = {}
    for index, feature in enumerate(features):
        if not isinstance(feature, Mapping):
            raise WhatIfError(f"{name}.features[{index}] must be an object")
        props = feature.get("properties")
        if not isinstance(props, Mapping):
            raise WhatIfError(f"{name}.features[{index}] is missing properties")
        point_id = props.get("point_id")
        if not isinstance(point_id, str) or not point_id:
            raise WhatIfError(f"{name}.features[{index}] has invalid point_id")
        if point_id in gaps:
            raise WhatIfError(f"{name} has duplicate feature {point_id!r}")
        gap_value = props.get("gap_min")
        if gap_value is None:
            gaps[point_id] = None
        else:
            if not _is_number(gap_value) or float(gap_value) < 0:
                raise WhatIfError(
                    f"{name} feature {point_id} has invalid gap_min {gap_value!r}"
                )
            gaps[point_id] = float(gap_value)
    return gaps


def diff(
    base: Mapping[str, Any],
    scenario: Mapping[str, Any],
    *,
    lengths: Mapping[str, float] | None = None,
) -> dict[str, float | None]:
    """Compare two gap collections for the same corridor run and slice.

    ``km_improved`` sums segment lengths whose known gap strictly decreased.
    ``total_minutes_saved`` is the net sum of ``(base - scenario) * length``
    over segments where both gaps are known (negative when a scenario
    worsens).  Segments with an unknown gap on either side are excluded from
    numeric sums; summary deltas are ``None`` when either summary is null.
    """
    base_summary = _summary_values(base, "base")
    scenario_summary = _summary_values(scenario, "scenario")
    base_gaps = _feature_gaps(base, "base")
    scenario_gaps = _feature_gaps(scenario, "scenario")
    if set(base_gaps) != set(scenario_gaps):
        raise WhatIfError("base and scenario features do not cover the same points")

    if lengths is not None:
        if not isinstance(lengths, Mapping):
            raise WhatIfError("lengths must be a mapping of point_id to km")
        segment_lengths: dict[str, float] = {}
        for point_id in base_gaps:
            value = lengths.get(point_id)
            if not _is_number(value) or float(value) <= 0:
                raise WhatIfError(f"invalid segment length for point {point_id!r}")
            segment_lengths[point_id] = float(value)
    else:
        # Standard emitted demand-point features represent one kilometre.
        segment_lengths = {point_id: 1.0 for point_id in base_gaps}

    km_improved = 0.0
    minutes_saved = 0.0
    for point_id in sorted(base_gaps):
        base_gap = base_gaps[point_id]
        scenario_gap = scenario_gaps[point_id]
        if base_gap is None or scenario_gap is None:
            continue
        length = segment_lengths[point_id]
        if scenario_gap < base_gap:
            km_improved += length
        minutes_saved += (base_gap - scenario_gap) * length

    return {
        "km_improved": round(km_improved, DELTA_PRECISION),
        "median_gap_delta_min": _summary_gap_delta(
            base_summary, scenario_summary, "median_gap_min"
        ),
        "worst_gap_delta_min": _summary_gap_delta(
            base_summary, scenario_summary, "worst_gap_min"
        ),
        "total_minutes_saved": round(minutes_saved, DELTA_PRECISION),
    }


def _validate_request(request: Any) -> dict[str, Any]:
    if not isinstance(request, Mapping):
        raise WhatIfError("what-if request must be an object")
    extra = set(request) - REQUEST_KEYS
    if extra:
        raise WhatIfError(
            f"what-if request has unknown field(s): {', '.join(sorted(extra))}"
        )
    corridor = request.get("corridor")
    if not isinstance(corridor, str) or not corridor.strip():
        raise WhatIfError("request.corridor must be a non-empty string")
    category = request.get("category")
    if not isinstance(category, str) or category not in VALID_CATEGORIES:
        raise WhatIfError(
            f"request.category must be one of {', '.join(VALID_CATEGORIES)}"
        )
    period = request.get("period")
    if not isinstance(period, str) or period not in VALID_PERIODS:
        raise WhatIfError(f"request.period must be one of {', '.join(VALID_PERIODS)}")
    stabilise_min = request.get("stabilise_min")
    if stabilise_min is not None and (
        isinstance(stabilise_min, bool)
        or not isinstance(stabilise_min, int)
        or stabilise_min not in VALID_STABILISE_SCENARIOS
    ):
        raise WhatIfError("request.stabilise_min must be 30 or 120")
    if "changes" not in request:
        raise WhatIfError("request.changes is required (use [] for no changes)")
    include_geojson = request.get("include_geojson", False)
    if not isinstance(include_geojson, bool):
        raise WhatIfError("request.include_geojson must be a boolean")
    return {
        "corridor": corridor,
        "category": category,
        "period": period,
        "stabilise_min": stabilise_min,
        "changes": request["changes"],
        "include_geojson": include_geojson,
    }


def run_whatif(
    request: Mapping[str, Any],
    *,
    conn: sqlite3.Connection | str | Any | None = None,
    rules_path: str | Any | None = None,
    speeds_path: str | Any | None = None,
    run_id: str | None = None,
    pack_version: str | None = None,
    now: Any = None,
) -> dict[str, Any]:
    """Run a what-if simulation and return a contract-shaped response.

    The baseline and scenario are both computed from the same routing run and
    stored travel tables only.  No OSRM request, database write or output-file
    write is performed.  ``stabilise_min`` is validated for contract
    compatibility; it does not alter gap summaries or staged scenario columns
    (the database schema always stores both staged scenarios).
    """
    validated = _validate_request(request)
    corridor_id = validated["corridor"]
    category = validated["category"]
    period = validated["period"]
    changes = validated["changes"]
    include_geojson = validated["include_geojson"]

    from . import gap as gap_engine

    with connection_scope(conn, require_exists=True) as con:
        try:
            run = resolve_run(con, corridor_id=corridor_id, run_id=run_id)
            hospitals = load_hospitals(con, gated=True)
            corridor = load_corridor(con, str(run["corridor_id"]))
            points = load_demand_points(con, str(run["corridor_id"]))
        except (DataError, GapError) as exc:
            raise WhatIfError(str(exc)) from exc

        base_hospitals = {hospital["id"]: hospital for hospital in hospitals}
        scenario_hospitals = apply(changes, base_hospitals)
        overrides = _scenario_overrides(base_hospitals, scenario_hospitals)
        lengths = _segment_lengths(corridor, points)

        common = {
            "conn": con,
            "corridor_id": str(run["corridor_id"]),
            "run_id": str(run["id"]),
            "rules_path": rules_path,
            "speeds_path": speeds_path,
            "write_db": False,
            "write_file": False,
            "pack_version": pack_version,
            "now": now,
        }
        try:
            base_collection = gap_engine.compute_gaps(category, period, **common)
            scenario_collection = gap_engine.compute_gaps(
                category,
                period,
                hospital_overrides=overrides,
                **common,
            )
        except GapError as exc:
            raise WhatIfError(str(exc)) from exc

        delta = diff(base_collection, scenario_collection, lengths=lengths)
        return {
            "base": copy.deepcopy(base_collection["summary"]),
            "scenario": copy.deepcopy(scenario_collection["summary"]),
            "delta": delta,
            "geojson": (
                copy.deepcopy(scenario_collection) if include_geojson else None
            ),
        }


def main() -> int:  # pragma: no cover - thin CLI entry point
    from .cli import main as cli_main

    return cli_main(["whatif"])
