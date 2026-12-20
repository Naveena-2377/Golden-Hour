"""Python destination-selection engine for the Golden Hour prototype (M2-03).

OWNER: M2. Mirrors ``docs/02_ARCHITECTURE.md`` sections 9.2 and 9.3 and must
produce the same contractual result as ``packages/engine/src/select.ts`` for
identical inputs.

The public ``select()`` function is pure and deterministic: it performs no
database or network I/O, never mutates its inputs, and never fabricates
missing routes. Invalid or incomplete input raises ``SelectionInputError``
(a ``ValueError`` subclass).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

__all__ = ["SelectionInputError", "select"]

_VALID_COLOURS = frozenset({"red", "yellow", "green"})
_VALID_PERIODS = frozenset({"day", "night"})
_VALID_LEVELS = frozenset({1, 2, 3})
_VALID_OWNERSHIPS = frozenset({"gov", "private"})


class SelectionInputError(ValueError):
    """Raised when ``select()`` receives invalid or incomplete input."""


def _is_number(value: Any) -> bool:
    """Return True for real JSON numbers, excluding booleans."""
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _require_finite_non_negative(value: Any, name: str) -> float:
    """Validate a finite, non-negative numeric value."""
    if not _is_number(value) or not math.isfinite(value) or value < 0:
        raise SelectionInputError(f"{name} must be a finite non-negative number")
    return value


def _round_half_away_seconds(value: float) -> int:
    """Round non-negative seconds to an integer, with exact halves rounded up.

    This matches JavaScript's ``Math.round`` for non-negative durations and
    avoids Python's banker's rounding (``round(2.5) == 2``).
    """
    _require_finite_non_negative(value, "duration")
    lower = math.floor(value)
    # ``value - lower`` is exact for the relevant double range; compare it
    # directly instead of forming ``value + 0.5`` (which can round early).
    return lower + 1 if value - lower >= 0.5 else lower


def _parse_utc(value: Any, name: str) -> datetime:
    """Parse an ISO 8601 timestamp and normalise it to UTC."""
    if not isinstance(value, str) or not value.strip():
        raise SelectionInputError(f"{name} must be an ISO 8601 timestamp string")
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise SelectionInputError(f"{name} is not a valid ISO 8601 timestamp: {value!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _normalise_exceptions(
    exceptions: Any, now: Any
) -> tuple[datetime, list[dict[str, Any]]]:
    """Validate exceptions and ``now``, returning UTC-normalised records.

    Original ``until_ts`` strings are preserved for the skipped-hospital
    result. Input objects are not mutated.
    """
    now_dt = _parse_utc(now, "now")
    if isinstance(exceptions, (str, bytes)) or not isinstance(exceptions, Sequence):
        raise SelectionInputError("exceptions must be a sequence")
    normalised: list[dict[str, Any]] = []
    for index, exc in enumerate(exceptions):
        if not isinstance(exc, Mapping):
            raise SelectionInputError(f"exceptions[{index}] must be an object")
        hospital_id = exc.get("hospital_id")
        capability = exc.get("capability")
        from_raw = exc.get("from_ts")
        until_raw = exc.get("until_ts")
        if not isinstance(hospital_id, str) or not hospital_id:
            raise SelectionInputError(
                f"exceptions[{index}].hospital_id must be a non-empty string"
            )
        if not isinstance(capability, str) or not capability:
            raise SelectionInputError(f"exceptions[{index}].capability must be a non-empty string")
        from_dt = _parse_utc(from_raw, f"exceptions[{index}].from_ts")
        until_dt = _parse_utc(until_raw, f"exceptions[{index}].until_ts")
        if until_dt <= from_dt:
            raise SelectionInputError(
                f"exceptions[{index}].until_ts must be after from_ts"
            )
        normalised.append(
            {
                "hospital_id": hospital_id,
                "capability": capability,
                "from_dt": from_dt,
                "until_dt": until_dt,
                "until_ts": until_raw,
            }
        )
    return now_dt, normalised


def _require_level(value: Any, name: str) -> int:
    """Validate a hospital designation level (1, 2 or 3)."""
    if not isinstance(value, int) or isinstance(value, bool) or value not in _VALID_LEVELS:
        raise SelectionInputError(f"{name} must be one of 1, 2, 3")
    return value


def _require_levels(value: Any, name: str) -> frozenset[int]:
    """Validate a non-string sequence of designation levels."""
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise SelectionInputError(f"{name} must be a sequence of levels")
    return frozenset(_require_level(level, name) for level in value)


def _read_required_capabilities(rules: Mapping[str, Any], colour: str) -> frozenset[str]:
    """Read the capability set required for ``colour`` from rules."""
    required_all = rules.get("required_capabilities")
    if not isinstance(required_all, Mapping):
        raise SelectionInputError("rules.required_capabilities must be an object")
    required = required_all.get(colour)
    if isinstance(required, (str, bytes)) or not isinstance(required, Sequence):
        raise SelectionInputError(f"rules.required_capabilities.{colour} must be a sequence")
    capabilities: list[str] = []
    for capability in required:
        if not isinstance(capability, str) or not capability:
            raise SelectionInputError(
                f"rules.required_capabilities.{colour} must contain non-empty strings"
            )
        capabilities.append(capability)
    return frozenset(capabilities)


def _destination_rules(rules: Mapping[str, Any]) -> Mapping[str, Any]:
    """Return the validated destination-rules mapping."""
    destination = rules.get("destination")
    if not isinstance(destination, Mapping):
        raise SelectionInputError("rules.destination must be an object")
    return destination


def _red_rules(rules: Mapping[str, Any]) -> tuple[int, frozenset[int]]:
    """Read red destination levels from rules. No distance threshold is used."""
    red = _destination_rules(rules).get("red")
    if not isinstance(red, Mapping):
        raise SelectionInputError("rules.destination.red must be an object")
    definitive_level = _require_level(
        red.get("definitive_level"), "rules.destination.red.definitive_level"
    )
    stabilise_levels = _require_levels(
        red.get("stabilise_levels"), "rules.destination.red.stabilise_levels"
    )
    return definitive_level, stabilise_levels


def _preferred_rules(rules: Mapping[str, Any], colour: str) -> tuple[str, frozenset[int]]:
    """Read preferred ownership and levels for yellow/green from rules."""
    colour_rules = _destination_rules(rules).get(colour)
    if not isinstance(colour_rules, Mapping):
        raise SelectionInputError(f"rules.destination.{colour} must be an object")
    prefer = colour_rules.get("prefer")
    if not isinstance(prefer, Mapping):
        raise SelectionInputError(f"rules.destination.{colour}.prefer must be an object")
    ownership = prefer.get("ownership")
    if not isinstance(ownership, str) or ownership not in _VALID_OWNERSHIPS:
        raise SelectionInputError(
            f"rules.destination.{colour}.prefer.ownership must be 'gov' or 'private'"
        )
    levels = _require_levels(
        prefer.get("levels"), f"rules.destination.{colour}.prefer.levels"
    )
    return ownership, levels


def _normalise_candidates(
    cands: Any, hospitals: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """Validate candidate tuples and their hospital references.

    Returns fresh internal records; neither ``cands`` nor ``hospitals`` is
    mutated. Duplicate hospital candidates are rejected.
    """
    if isinstance(cands, (str, bytes)) or not isinstance(cands, Sequence):
        raise SelectionInputError("point.cands must be a sequence")
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, candidate in enumerate(cands):
        if (
            isinstance(candidate, (str, bytes))
            or not isinstance(candidate, Sequence)
            or len(candidate) != 3
        ):
            raise SelectionInputError(
                f"point.cands[{index}] must be [hospital_id, seconds, metres]"
            )
        hospital_id, base_seconds, metres = candidate
        if not isinstance(hospital_id, str) or not hospital_id:
            raise SelectionInputError(
                f"point.cands[{index}] hospital_id must be a non-empty string"
            )
        if hospital_id in seen:
            raise SelectionInputError(f"duplicate candidate hospital {hospital_id!r}")
        seen.add(hospital_id)
        _require_finite_non_negative(
            base_seconds, f"point.cands[{index}] base seconds"
        )
        _require_finite_non_negative(metres, f"point.cands[{index}] metres")
        hospital = hospitals.get(hospital_id)
        if not isinstance(hospital, Mapping):
            raise SelectionInputError(
                f"candidate references missing hospital {hospital_id!r}"
            )
        level = hospital.get("level")
        if (
            not isinstance(level, int)
            or isinstance(level, bool)
            or level not in _VALID_LEVELS
        ):
            raise SelectionInputError(f"hospitals[{hospital_id!r}].level must be 1, 2 or 3")
        ownership = hospital.get("ownership")
        if not isinstance(ownership, str) or ownership not in _VALID_OWNERSHIPS:
            raise SelectionInputError(
                f"hospitals[{hospital_id!r}].ownership must be 'gov' or 'private'"
            )
        records.append(
            {
                "id": hospital_id,
                "base_seconds": base_seconds,
                "metres": metres,
                "level": level,
                "ownership": ownership,
            }
        )
    return records


def _split_by_exception(
    candidates: Sequence[Mapping[str, Any]],
    required_capabilities: frozenset[str],
    exceptions: Sequence[Mapping[str, Any]],
    now_dt: datetime,
) -> tuple[list[Mapping[str, Any]], list[dict[str, str]]]:
    """Filter candidates using active capability exceptions (section 9.2)."""
    ok: list[Mapping[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for candidate in candidates:
        hospital_id = candidate["id"]
        hit = next(
            (
                excuse
                for excuse in exceptions
                if excuse["hospital_id"] == hospital_id
                and excuse["capability"] in required_capabilities
                and excuse["from_dt"] <= now_dt < excuse["until_dt"]
            ),
            None,
        )
        if hit is not None:
            skipped.append(
                {
                    "hospital_id": hospital_id,
                    "capability": hit["capability"],
                    "until_ts": hit["until_ts"],
                }
            )
        else:
            ok.append(candidate)
    return ok, skipped


def _first(
    candidates: Sequence[Mapping[str, Any]],
    *,
    levels: frozenset[int] | None = None,
    ownership: str | None = None,
    max_metres: float | None = None,
) -> Mapping[str, Any] | None:
    """Return the first already-sorted candidate matching all given filters."""
    for candidate in candidates:
        if levels is not None and candidate["level"] not in levels:
            continue
        if ownership is not None and candidate["ownership"] != ownership:
            continue
        if max_metres is not None and candidate["metres"] > max_metres:
            continue
        return candidate
    return None


def _speed_multiplier(pack: Mapping[str, Any], period: str) -> float:
    """Read and validate the period speed-assumption multiplier from the pack.

    The value is applied once to each candidate's base seconds and once to any
    required hospital-to-hospital second leg; it is never applied twice.
    """
    if not isinstance(period, str) or period not in _VALID_PERIODS:
        raise SelectionInputError("period must be 'day' or 'night'")
    speed = pack.get("speed")
    if not isinstance(speed, Mapping):
        raise SelectionInputError("pack.speed must be an object")
    multiplier = speed.get(period)
    if not _is_number(multiplier) or not math.isfinite(multiplier) or multiplier <= 0:
        raise SelectionInputError(f"pack.speed.{period} must be a finite positive number")
    return multiplier


def _build_legs(
    plan: Sequence[Mapping[str, Any]],
    pack: Mapping[str, Any],
    multiplier: float,
) -> list[dict[str, Any]]:
    """Build contractual plan legs, validating any required hospital-to-hospital route.

    First-leg seconds were already multiplied once while scoring candidates.
    Each required second leg multiplies its stored h2h base seconds by the same
    period multiplier exactly once; non-travel scenario durations are untouched.
    """
    legs: list[dict[str, Any]] = []
    for index, candidate in enumerate(plan):
        if index == 0:
            legs.append(
                {
                    "hospital_id": candidate["id"],
                    "seconds": candidate["seconds"],
                    "metres": candidate["metres"],
                    "from": None,
                }
            )
            continue
        origin = plan[0]["id"]
        h2h = pack.get("h2h")
        if not isinstance(h2h, Mapping):
            raise SelectionInputError("pack.h2h must be an object when a second leg is required")
        routes = h2h.get(origin)
        if not isinstance(routes, Mapping) or candidate["id"] not in routes:
            raise SelectionInputError(
                f"missing h2h route from {origin!r} to {candidate['id']!r}"
            )
        route = routes[candidate["id"]]
        if (
            isinstance(route, (str, bytes))
            or not isinstance(route, Sequence)
            or len(route) != 2
        ):
            raise SelectionInputError(
                f"h2h route from {origin!r} to {candidate['id']!r} must be [seconds, metres]"
            )
        raw_seconds, metres = route
        _require_finite_non_negative(
            raw_seconds, f"h2h route from {origin!r} to {candidate['id']!r} seconds"
        )
        _require_finite_non_negative(
            metres, f"h2h route from {origin!r} to {candidate['id']!r} metres"
        )
        legs.append(
            {
                "hospital_id": candidate["id"],
                "seconds": _round_half_away_seconds(raw_seconds * multiplier),
                "metres": metres,
                "from": origin,
            }
        )
    return legs


def select(
    colour: str,
    point: Mapping[str, Any],
    pack: Mapping[str, Any],
    exceptions: Sequence[Mapping[str, Any]],
    now: str,
    period: str = "day",
) -> dict[str, Any]:
    """Select a hospital destination plan for a demand point.

    Implements the frozen contract in ``docs/02_ARCHITECTURE.md`` sections 9.2
    and 9.3. Thresholds, destination preferences, required capabilities and
    speed multipliers are read from the supplied ``pack``; nothing is
    hard-coded beyond the contractual reason codes and ordering rules.

    Parameters
    ----------
    colour:
        Triage colour: ``"red"``, ``"yellow"`` or ``"green"``.
    point:
        Demand point mapping containing a ``"cands"`` sequence of
        ``[hospital_id, base_seconds, metres]`` tuples.
    pack:
        Pack mapping containing ``"rules"``, ``"hospitals"``, ``"speed"`` and
        (when a second leg is needed) ``"h2h"``.
    exceptions:
        Sequence of capability-exception mappings with ``hospital_id``,
        ``capability``, ``from_ts`` and ``until_ts``. An exception is active
        when ``from_ts <= now < until_ts``.
    now:
        ISO 8601 evaluation timestamp.
    period:
        ``"day"`` (default) or ``"night"``.

    Returns
    -------
    dict
        ``{"plan": [...], "alternatives": [...], "reason": str, "skipped": [...]}``
        matching the frozen ``SelectResult`` contract.

    Raises
    ------
    SelectionInputError
        If any input value is missing, malformed, non-finite, negative where a
        duration/distance is required, duplicated, references an unknown
        hospital, or requires a hospital-to-hospital route that is missing or
        invalid. Missing routes are never fabricated.
    """
    if not isinstance(colour, str) or colour not in _VALID_COLOURS:
        raise SelectionInputError("colour must be 'red', 'yellow' or 'green'")
    if not isinstance(point, Mapping):
        raise SelectionInputError("point must be an object")
    if not isinstance(pack, Mapping):
        raise SelectionInputError("pack must be an object")

    multiplier = _speed_multiplier(pack, period)
    now_dt, normalised_exceptions = _normalise_exceptions(exceptions, now)

    rules = pack.get("rules")
    if not isinstance(rules, Mapping):
        raise SelectionInputError("pack.rules must be an object")
    required_capabilities = _read_required_capabilities(rules, colour)
    hospitals = pack.get("hospitals")
    if not isinstance(hospitals, Mapping):
        raise SelectionInputError("pack.hospitals must be an object")

    candidates = _normalise_candidates(point.get("cands"), hospitals)
    ok_candidates, skipped = _split_by_exception(
        candidates, required_capabilities, normalised_exceptions, now_dt
    )

    ok: list[dict[str, Any]] = [
        {
            "id": candidate["id"],
            "seconds": _round_half_away_seconds(candidate["base_seconds"] * multiplier),
            "metres": candidate["metres"],
            "level": candidate["level"],
            "ownership": candidate["ownership"],
        }
        for candidate in ok_candidates
    ]
    ok.sort(
        key=lambda candidate: (
            candidate["seconds"],
            candidate["ownership"] != "gov",
            candidate["level"],
            candidate["id"],
        )
    )

    plan: list[dict[str, Any]] = []
    reason = "NONE"
    stabilise: dict[str, Any] | None = None

    if colour == "red":
        definitive_level, stabilise_levels = _red_rules(rules)
        definitive = frozenset({definitive_level})
        # Nearest Level 1 by road estimate (no distance cut-off), unless a stabilise
        # hospital is reached sooner.
        l1 = _first(ok, levels=definitive)
        stab = _first(ok, levels=stabilise_levels)
        if l1 is not None:
            plan, reason = [l1], "L1_NEAREST"
            if stab is not None and stab["seconds"] < l1["seconds"]:
                # Same validated path as any second leg (missing h2h raises).
                stab_leg, transfer_leg = _build_legs([stab, l1], pack, multiplier)
                stabilise = {
                    "hospital_id": stab["id"],
                    "seconds": stab_leg["seconds"],
                    "metres": stab_leg["metres"],
                    "from": None,
                    "status": "requires_protocol",
                    "transfer": transfer_leg,
                }
        elif stab is not None:
            # Fallback only when no Level 1 candidate exists at all.
            plan, reason = [stab], "NO_L1_FOUND"
    else:
        preferred_ownership, preferred_levels = _preferred_rules(rules, colour)
        pick = _first(ok, levels=preferred_levels, ownership=preferred_ownership)
        if pick is None:
            pick = _first(ok, ownership=preferred_ownership)
        if pick is None:
            pick = _first(ok)
        if pick is not None:
            plan, reason = [pick], "PREFERRED"

    plan_ids = {candidate["id"] for candidate in plan}
    alternatives = [
        candidate["id"] for candidate in ok if candidate["id"] not in plan_ids
    ][:2]
    legs = _build_legs(plan, pack, multiplier)
    return {
        "plan": legs,
        "stabilise_option": stabilise,
        "alternatives": alternatives,
        "reason": reason,
        "skipped": skipped,
    }
