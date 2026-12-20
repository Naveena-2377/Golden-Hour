"""Shared pipeline helpers owned by M2.

Small, dependency-light utilities used by the routing, gap, pack and CLI
modules. Nothing here performs I/O at import time.
"""

from __future__ import annotations

import json
import math
import os
import re
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_URL = "sqlite:///data/out/golden.db"
DEFAULT_RULES_PATH = ROOT / "config" / "rules.yaml"
DEFAULT_SPEEDS_PATH = ROOT / "config" / "speeds.yaml"
DEFAULT_CORRIDOR_PATH = ROOT / "config" / "corridor.yaml"
DEFAULT_PACK_DIR = ROOT / "data" / "out" / "packs"
DEFAULT_GAP_DIR = ROOT / "data" / "out" / "gaps"

# Initial day/night multipliers are placeholders, not measured calibration.
# The frozen Pack schema stores only the numeric speed values; the label is
# carried by config/speeds.yaml, GeoJSON ``meta.assumptions``, reports and
# pipeline/SPEED_ASSUMPTIONS.md.
PLACEHOLDER_SPEED_MULTIPLIER = 1.0
SPEED_ASSUMPTION_WARNING = (
    "day/night speed multipliers are placeholder assumptions (1.0); "
    "calibration is pending M1 road-leg observations"
)

VALID_CATEGORIES = ("red", "yellow", "green")
VALID_PERIODS = ("day", "night")
VALID_DIRS = ("F", "R")
VALID_CAPABILITIES = ("emergency", "surgery", "ct", "blood")
VALID_OWNERSHIPS = ("gov", "private")
VALID_LEVELS = (1, 2, 3)
TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
POINT_ID_RE = re.compile(r"^P\d{4}[FR]$")
VERSION_RE = re.compile(r"^\d{4}\.\d{2}\.\d+$")


class PipelineError(Exception):
    """Base error for pipeline input, configuration and data problems."""


class ConfigError(PipelineError):
    """Configuration file is missing or malformed."""


class DataError(PipelineError):
    """Database row or fixture data is malformed."""


class RoutingError(PipelineError):
    """Routing request or routing result is invalid."""


class RoutingValidationError(RoutingError):
    """Routing input/config validation failed before an OSRM request."""


class GapError(PipelineError):
    """Gap calculation cannot be completed safely."""


class WhatIfError(PipelineError):
    """What-if scenario request or computation is invalid."""


class PackError(PipelineError):
    """Pack generation or validation failed."""


class PackValidationError(PackError):
    """Pack or manifest violates the frozen contract."""


class PackVersionError(PackValidationError):
    """Pack version is invalid or already exists."""


def parse_sqlite_url(value: str | os.PathLike[str]) -> str:
    """Return the filesystem path (or ``:memory:``) for a SQLite URL/path."""
    text = os.fspath(value).strip()
    if not text:
        raise ConfigError("database URL/path is empty")
    if text == ":memory:":
        return text
    if text.startswith("sqlite:///"):
        text = text[len("sqlite:///") :]
    elif text.startswith("sqlite://"):
        parsed = urlparse(text)
        text = parsed.path
    elif "://" in text:
        raise ConfigError(f"unsupported database URL: {value!r}")
    if text in (":memory:", ""):
        return ":memory:"
    return text


def configure_connection(conn: sqlite3.Connection) -> sqlite3.Connection:
    """Apply the project SQLite pragmas and row factory."""
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        conn.execute("PRAGMA journal_mode = WAL")
    except sqlite3.DatabaseError:
        # In-memory databases and read-only handles cannot change journal mode.
        pass
    return conn


@contextmanager
def connection_scope(
    target: sqlite3.Connection | str | os.PathLike[str] | None = None,
    *,
    require_exists: bool = True,
) -> Iterator[sqlite3.Connection]:
    """Yield a configured connection; close it only if this helper opened it."""
    if isinstance(target, sqlite3.Connection):
        yield configure_connection(target)
        return
    raw = target if target is not None else os.getenv("DATABASE_URL", DEFAULT_DB_URL)
    path = parse_sqlite_url(raw)
    if path != ":memory:":
        db_path = Path(path)
        if require_exists and not db_path.exists():
            raise PipelineError(f"database not found: {db_path}")
        if not require_exists:
            db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        configure_connection(conn)
        yield conn
    finally:
        conn.close()


def utc_now() -> datetime:
    return datetime.now(UTC)


def iso_utc(moment: datetime | None = None) -> str:
    value = moment or utc_now()
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    value = value.astimezone(UTC)
    return value.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def require_finite_number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise DataError(f"{name} must be a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise DataError(f"{name} must be a finite number")
    return number


def require_non_negative_number(value: Any, name: str) -> float:
    number = require_finite_number(value, name)
    if number < 0:
        raise DataError(f"{name} must be non-negative")
    return number


def require_positive_number(value: Any, name: str) -> float:
    number = require_finite_number(value, name)
    if number <= 0:
        raise DataError(f"{name} must be positive")
    return number


def round_half_away(value: float) -> int:
    """Round a finite non-negative number with exact halves away from zero."""
    number = require_non_negative_number(value, "duration")
    lower = math.floor(number)
    return lower + 1 if number - lower >= 0.5 else lower


def validate_lat_lon(lat: Any, lon: Any, name: str = "coordinate") -> tuple[float, float]:
    lat_f = require_finite_number(lat, f"{name} latitude")
    lon_f = require_finite_number(lon, f"{name} longitude")
    if not -90.0 <= lat_f <= 90.0:
        raise DataError(f"{name} latitude out of range: {lat_f}")
    if not -180.0 <= lon_f <= 180.0:
        raise DataError(f"{name} longitude out of range: {lon_f}")
    return lat_f, lon_f


def validate_hhmm(value: Any, name: str = "time") -> str:
    if not isinstance(value, str) or not TIME_RE.match(value):
        raise ConfigError(f"{name} must be HH:MM (24-hour)")
    return value


def load_yaml(path: str | os.PathLike[str] | None, default: Path) -> dict[str, Any]:
    target = Path(path) if path is not None else default
    if not target.exists():
        raise ConfigError(f"configuration file not found: {target}")
    try:
        parsed = yaml.safe_load(target.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise ConfigError(f"cannot read configuration {target}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise ConfigError(f"configuration {target} must be a YAML mapping")
    return parsed


def load_speeds_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    raw = load_yaml(path, DEFAULT_SPEEDS_PATH)
    day = require_positive_number(raw.get("day"), "speeds.day")
    night = require_positive_number(raw.get("night"), "speeds.night")
    night_from = validate_hhmm(raw.get("night_from"), "speeds.night_from")
    night_to = validate_hhmm(raw.get("night_to"), "speeds.night_to")
    scenarios_raw = raw.get("stabilise_scenarios_min", [30, 120])
    if not isinstance(scenarios_raw, list) or not scenarios_raw:
        raise ConfigError("speeds.stabilise_scenarios_min must be a non-empty list")
    scenarios: list[int] = []
    for index, item in enumerate(scenarios_raw):
        if isinstance(item, bool) or not isinstance(item, int) or item not in (30, 120):
            raise ConfigError(
                f"speeds.stabilise_scenarios_min[{index}] must be 30 or 120"
            )
        if item not in scenarios:
            scenarios.append(item)
    handover = raw.get("handover_min", 0)
    handover_value = require_non_negative_number(handover, "speeds.handover_min")
    return {
        "day": day,
        "night": night,
        "night_from": night_from,
        "night_to": night_to,
        "stabilise_scenarios_min": scenarios,
        "handover_min": handover_value,
    }


def speed_assumption_warnings(speed_day: float, speed_night: float) -> list[str]:
    """Return the placeholder-assumption warning while both multipliers stay 1.0."""
    if (
        speed_day == PLACEHOLDER_SPEED_MULTIPLIER
        and speed_night == PLACEHOLDER_SPEED_MULTIPLIER
    ):
        return [SPEED_ASSUMPTION_WARNING]
    return []


def load_rules_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    raw = load_yaml(path, DEFAULT_RULES_PATH)
    return raw


def load_rules(
    conn: sqlite3.Connection,
    version: str | None = None,
    *,
    config_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """Load a versioned rule set, preferring the database row when present.

    The configuration file is a safe fallback for local demo runs where the
    pipeline has not yet inserted the ``rule_set`` row. Its version must match
    the requested version.
    """
    if version is not None:
        row = conn.execute(
            "SELECT version, body, status, approved_by, approved_on "
            "FROM rule_set WHERE version = ?",
            (str(version),),
        ).fetchone()
        if row is not None:
            try:
                body = yaml.safe_load(row["body"]) if row["body"] else {}
            except yaml.YAMLError as exc:
                raise DataError(f"rule_set {version} body is invalid: {exc}") from exc
            if not isinstance(body, dict):
                raise DataError(f"rule_set {version} body must be a mapping")
            body = dict(body)
            body["version"] = row["version"]
            body["status"] = row["status"]
            body["approved_by"] = row["approved_by"]
            body["approved_on"] = row["approved_on"]
            return body
    config = load_rules_config(config_path)
    if version is not None and str(config.get("version")) != str(version):
        raise DataError(
            f"rule set {version} not found in database and config version "
            f"{config.get('version')!r} does not match"
        )
    return config


CANDIDATE_COORDS_ENV = "GOLDEN_ALLOW_CANDIDATE_COORDS"


def candidate_coords_allowed() -> bool:
    """Opt-in only: allow hospitals whose coordinates are OSM candidates (coords_checked=0).

    Default is off, so the production gate is unchanged. When set to 1, packs and routes
    may include unchecked hospitals; the pack keeps its designated_not_verified status.
    """
    return os.environ.get(CANDIDATE_COORDS_ENV) == "1"


def load_hospitals(
    conn: sqlite3.Connection, *, gated: bool = True
) -> list[dict[str, Any]]:
    """Load hospitals with their resolved designation level.

    When ``gated`` is true only checked, sourced hospitals with at least one
    designation are returned. That mirrors the pack data gate.
    """
    rows = conn.execute(
        """
        SELECT h.id, h.name_en, h.name_ta, h.lat, h.lon, h.address,
               h.ownership, h.phone, h.phone_verified, h.is_emergency,
               h.coords_checked, h.source_id, h.updated_on,
               s.name AS source_name, s.retrieved_on AS source_retrieved_on,
               (SELECT MIN(d.level) FROM designation d
                 WHERE d.hospital_id = h.id) AS level
        FROM hospital h
        LEFT JOIN source s ON s.id = h.source_id
        ORDER BY h.id
        """
    ).fetchall()
    hospitals: list[dict[str, Any]] = []
    for row in rows:
        if row["ownership"] not in VALID_OWNERSHIPS:
            raise DataError(f"hospital {row['id']} has invalid ownership")
        lat, lon = validate_lat_lon(row["lat"], row["lon"], f"hospital {row['id']}")
        level = row["level"]
        if level is not None and level not in VALID_LEVELS:
            raise DataError(f"hospital {row['id']} has invalid level {level!r}")
        if gated:
            if (not row["coords_checked"] and not candidate_coords_allowed()) or row["source_id"] is None:
                continue
            if level is None:
                continue
            if not row["source_name"]:
                raise DataError(f"hospital {row['id']} source name is empty")
            try:
                date.fromisoformat(str(row["updated_on"]))
            except ValueError as exc:
                raise DataError(
                    f"hospital {row['id']} has invalid updated_on {row['updated_on']!r}"
                ) from exc
        hospitals.append(
            {
                "id": row["id"],
                "name_en": row["name_en"],
                "name_ta": row["name_ta"],
                "lat": lat,
                "lon": lon,
                "address": row["address"],
                "ownership": row["ownership"],
                "phone": row["phone"],
                "phone_verified": bool(row["phone_verified"]),
                "is_emergency": bool(row["is_emergency"]),
                "coords_checked": bool(row["coords_checked"]),
                "source_id": row["source_id"],
                "updated_on": row["updated_on"],
                "source_name": row["source_name"],
                "source_retrieved_on": row["source_retrieved_on"],
                "level": int(level) if level is not None else None,
            }
        )
    return hospitals


def load_corridor(conn: sqlite3.Connection, corridor_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM corridor WHERE id = ?", (str(corridor_id),)
    ).fetchone()
    if row is None:
        raise DataError(f"corridor not found: {corridor_id!r}")
    km_min = require_finite_number(row["km_min"], "corridor.km_min")
    km_max = require_finite_number(row["km_max"], "corridor.km_max")
    if km_max <= km_min:
        raise DataError("corridor.km_max must be greater than km_min")
    return {
        "id": row["id"],
        "name": row["name"],
        "highway": row["highway"],
        "km_min": km_min,
        "km_max": km_max,
        "dir_labels": {
            "F": {
                "en": row["dir_label_f_en"] or "",
                "ta": row["dir_label_f_ta"] or row["dir_label_f_en"] or "",
            },
            "R": {
                "en": row["dir_label_r_en"] or "",
                "ta": row["dir_label_r_ta"] or row["dir_label_r_en"] or "",
            },
        },
        "geojson_text": row["geojson"],
    }


def normalise_geojson_linestring(geojson: Any) -> list[tuple[float, float]]:
    """Return [(lon, lat), ...] for a GeoJSON LineString or wrapper."""
    data: Any = geojson
    if isinstance(geojson, str):
        try:
            import json

            data = json.loads(geojson)
        except (TypeError, ValueError) as exc:
            raise DataError("corridor geojson is not valid JSON") from exc
    if not isinstance(data, dict):
        raise DataError("corridor geometry must be a GeoJSON object")
    if data.get("type") == "FeatureCollection":
        features = data.get("features")
        if not isinstance(features, list):
            raise DataError("corridor FeatureCollection has no features list")
        candidates = [
            feature
            for feature in features
            if isinstance(feature, dict)
            and isinstance(feature.get("geometry"), dict)
            and feature["geometry"].get("type") == "LineString"
        ]
        if not candidates:
            raise DataError("corridor FeatureCollection has no LineString feature")
        geometry = candidates[0]["geometry"]
    elif data.get("type") == "Feature":
        geometry = data.get("geometry")
        if not isinstance(geometry, dict):
            raise DataError("corridor Feature has no geometry")
    else:
        geometry = data
    if not isinstance(geometry, dict) or geometry.get("type") != "LineString":
        raise DataError("corridor geometry must be a LineString")
    raw_coords = geometry.get("coordinates")
    if not isinstance(raw_coords, list) or len(raw_coords) < 2:
        raise DataError("corridor LineString must have at least two coordinates")
    coords: list[tuple[float, float]] = []
    for index, pair in enumerate(raw_coords):
        if not isinstance(pair, (list, tuple)) or len(pair) < 2:
            raise DataError(f"corridor coordinate {index} must be [lon, lat]")
        lat, lon = validate_lat_lon(pair[1], pair[0], f"corridor coordinate {index}")
        coords.append((lon, lat))
    return coords


def haversine_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    radius = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(d_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    )
    return 2 * radius * math.asin(min(1.0, math.sqrt(a)))


def initial_bearing_deg(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_lambda = math.radians(lon2 - lon1)
    x = math.sin(d_lambda) * math.cos(phi2)
    y = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(
        d_lambda
    )
    return (math.degrees(math.atan2(x, y)) + 360.0) % 360.0


def cumulative_lengths(coords: list[tuple[float, float]]) -> list[float]:
    cumulative = [0.0]
    for index in range(1, len(coords)):
        lon1, lat1 = coords[index - 1]
        lon2, lat2 = coords[index]
        cumulative.append(
            cumulative[-1] + haversine_m(lon1, lat1, lon2, lat2)
        )
    return cumulative


def project_point_to_polyline(
    lon: float,
    lat: float,
    coords: list[tuple[float, float]],
    cumulative: list[float],
) -> dict[str, float]:
    """Project a point onto a polyline in a local metric approximation."""
    if len(coords) < 2:
        raise DataError("polyline must have at least two coordinates")
    # Local equirectangular meters around (lon, lat); adequate for a corridor.
    meters_per_deg_lat = 110540.0
    meters_per_deg_lon = 111320.0 * max(0.01, math.cos(math.radians(lat)))
    best: dict[str, float] | None = None
    for index in range(len(coords) - 1):
        lon1, lat1 = coords[index]
        lon2, lat2 = coords[index + 1]
        x1 = (lon1 - lon) * meters_per_deg_lon
        y1 = (lat1 - lat) * meters_per_deg_lat
        x2 = (lon2 - lon) * meters_per_deg_lon
        y2 = (lat2 - lat) * meters_per_deg_lat
        dx, dy = x2 - x1, y2 - y1
        seg_len_sq = dx * dx + dy * dy
        if seg_len_sq <= 0:
            t = 0.0
        else:
            t = max(0.0, min(1.0, -(x1 * dx + y1 * dy) / seg_len_sq))
        px, py = x1 + t * dx, y1 + t * dy
        distance = math.hypot(px, py)
        along = cumulative[index] + t * (cumulative[index + 1] - cumulative[index])
        if best is None or distance < best["distance_m"]:
            best = {
                "distance_m": distance,
                "along_m": along,
                "segment": float(index),
                "t": t,
            }
    assert best is not None
    return best


def prepare_corridor_geometry(
    coords: list[tuple[float, float]],
    demand_points: list[dict[str, Any]],
    *,
    max_point_distance_m: float | None = None,
) -> tuple[list[tuple[float, float]], list[float], float]:
    """Orient corridor geometry so distance increases with km; validate points."""
    if len(coords) < 2:
        raise DataError("corridor LineString must have at least two coordinates")
    cumulative = cumulative_lengths(coords)
    total = cumulative[-1]
    if total <= 0:
        raise DataError("corridor geometry has zero length")
    oriented = list(coords)
    if demand_points:
        min_km = min(point["km"] for point in demand_points)
        max_km = max(point["km"] for point in demand_points)
        if max_km > min_km:
            min_positions: list[float] = []
            max_positions: list[float] = []
            for point in demand_points:
                proj = project_point_to_polyline(
                    point["lon"], point["lat"], oriented, cumulative
                )
                if point["km"] == min_km:
                    min_positions.append(proj["along_m"])
                elif point["km"] == max_km:
                    max_positions.append(proj["along_m"])
            if min_positions and max_positions and (
                (sum(min_positions) / len(min_positions))
                > (sum(max_positions) / len(max_positions))
            ):
                oriented = list(reversed(coords))
                cumulative = cumulative_lengths(oriented)
                total = cumulative[-1]
    if max_point_distance_m is not None and demand_points:
        for point in demand_points:
            proj = project_point_to_polyline(
                point["lon"], point["lat"], oriented, cumulative
            )
            if proj["distance_m"] > max_point_distance_m:
                raise DataError(
                    f"demand point {point['id']} is {proj['distance_m']:.0f} m "
                    "from corridor geometry"
                )
    return oriented, cumulative, total


def interpolate_polyline(
    coords: list[tuple[float, float]],
    cumulative: list[float],
    distance_m: float,
) -> tuple[float, float]:
    total = cumulative[-1]
    target = max(0.0, min(total, distance_m))
    if target <= 0:
        return coords[0]
    if target >= total:
        return coords[-1]
    lo, hi = 0, len(cumulative) - 1
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if cumulative[mid] <= target:
            lo = mid
        else:
            hi = mid
    span = cumulative[hi] - cumulative[lo]
    t = 0.0 if span <= 0 else (target - cumulative[lo]) / span
    lon = coords[lo][0] + t * (coords[hi][0] - coords[lo][0])
    lat = coords[lo][1] + t * (coords[hi][1] - coords[lo][1])
    return lon, lat


def slice_polyline(
    coords: list[tuple[float, float]],
    cumulative: list[float],
    start_m: float,
    end_m: float,
) -> list[tuple[float, float]]:
    """Return a coordinate slice between two along-line distances.

    Reverse order is preserved when ``start_m > end_m``.
    """
    total = cumulative[-1]
    reverse = start_m > end_m
    low, high = (end_m, start_m) if reverse else (start_m, end_m)
    low = max(0.0, min(total, low))
    high = max(0.0, min(total, high))
    if high <= low + 1e-9:
        raise DataError("cannot build a zero-length corridor segment")
    start_pt = interpolate_polyline(coords, cumulative, low)
    end_pt = interpolate_polyline(coords, cumulative, high)
    points: list[tuple[float, float]] = [start_pt]
    for vertex, along in zip(coords, cumulative):
        if low + 1e-7 < along < high - 1e-7:
            points.append(vertex)
    points.append(end_pt)
    deduped: list[tuple[float, float]] = []
    for point in points:
        if not deduped or haversine_m(
            deduped[-1][0], deduped[-1][1], point[0], point[1]
        ) > 1e-6:
            deduped.append(point)
    if len(deduped) < 2:
        deduped = [start_pt, end_pt]
    if reverse:
        deduped.reverse()
    return deduped


def km_to_distance(km: float, corridor: dict[str, Any], total_m: float) -> float:
    span = corridor["km_max"] - corridor["km_min"]
    return (km - corridor["km_min"]) / span * total_m


def load_demand_points(
    conn: sqlite3.Connection, corridor_id: str
) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, corridor_id, km, direction, lat, lon, black_spot "
        "FROM demand_point WHERE corridor_id = ? "
        "ORDER BY direction, km, id",
        (str(corridor_id),),
    ).fetchall()
    points: list[dict[str, Any]] = []
    for row in rows:
        lat, lon = validate_lat_lon(row["lat"], row["lon"], f"demand point {row['id']}")
        points.append(
            {
                "id": row["id"],
                "corridor_id": row["corridor_id"],
                "km": require_finite_number(row["km"], f"{row['id']}.km"),
                "dir": row["direction"],
                "direction": row["direction"],
                "lat": lat,
                "lon": lon,
                "black_spot": row["black_spot"],
            }
        )
    return points


def validate_demand_points(
    points: list[dict[str, Any]], corridor: dict[str, Any]
) -> None:
    if not points:
        raise DataError("corridor has no demand points")
    seen_ids: set[str] = set()
    seen_km: set[tuple[float, str]] = set()
    for point in points:
        pid = point.get("id")
        direction = point.get("dir", point.get("direction"))
        if not isinstance(pid, str) or not POINT_ID_RE.match(pid):
            raise DataError(f"invalid demand point id: {pid!r}")
        if pid in seen_ids:
            raise DataError(f"duplicate demand point id: {pid}")
        seen_ids.add(pid)
        if direction not in VALID_DIRS:
            raise DataError(f"invalid demand point direction: {direction!r}")
        km = require_finite_number(point.get("km"), f"{pid}.km")
        if km < corridor["km_min"] - 1e-9 or km > corridor["km_max"] + 1e-9:
            raise DataError(f"demand point {pid} km {km} is outside corridor bounds")
        key = (km, direction)
        if key in seen_km:
            raise DataError(f"duplicate directional demand point at km {km} ({direction})")
        seen_km.add(key)
        expected = f"P{round(km * 10):04d}{direction}"
        if pid != expected:
            raise DataError(
                f"demand point {pid} does not match FD-9 id {expected} for km {km} {direction}"
            )
        validate_lat_lon(point.get("lat"), point.get("lon"), f"demand point {pid}")


def ensure_run_complete(
    run: Mapping[str, Any],
    *,
    error_cls: type[PipelineError] = DataError,
) -> None:
    """Reject a routing run whose JSON notes explicitly mark it incomplete.

    ``run.notes`` is free text in the schema, so notes that are absent or do
    not look like a JSON object are left untouched for compatibility.  A JSON
    object must parse and must not carry ``"complete": false``; both problems
    are reported instead of being silently treated as a successful run.
    """
    notes = run.get("notes")
    if not isinstance(notes, str) or not notes.strip().startswith("{"):
        return
    try:
        parsed = json.loads(notes)
    except ValueError as exc:
        raise error_cls(f"run {run.get('id')} notes are invalid JSON") from exc
    if isinstance(parsed, dict) and parsed.get("complete") is False:
        raise error_cls(f"routing run {run.get('id')} is incomplete")


def resolve_run(
    conn: sqlite3.Connection,
    *,
    corridor_id: str | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    """Load one routing run and reject incomplete runs before dependent work."""
    if run_id is not None:
        row = conn.execute("SELECT * FROM run WHERE id = ?", (str(run_id),)).fetchone()
        if row is None:
            raise DataError(f"run not found: {run_id!r}")
    else:
        if corridor_id is None:
            raise DataError("run_id or corridor_id is required")
        row = conn.execute(
            "SELECT * FROM run WHERE corridor_id = ? ORDER BY started_at DESC, id DESC LIMIT 1",
            (str(corridor_id),),
        ).fetchone()
        if row is None:
            raise DataError(f"no routing run found for corridor {corridor_id!r}")
    run = dict(row)
    if corridor_id is not None and run["corridor_id"] != corridor_id:
        raise DataError(
            f"run {run['id']} belongs to corridor {run['corridor_id']!r}, "
            f"not {corridor_id!r}"
        )
    ensure_run_complete(run)
    return run


def read_corridor_config(path: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    return load_yaml(path, DEFAULT_CORRIDOR_PATH)


def next_pack_version(
    conn: sqlite3.Connection,
    corridor_id: str,
    moment: datetime | None = None,
) -> str:
    """Return the next deterministic ``YYYY.MM.N`` pack version for a corridor.

    The month comes from the UTC build time. Existing database releases are
    considered here; callers also check output files before writing.
    """
    stamp = moment or utc_now()
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    stamp = stamp.astimezone(UTC)
    prefix = stamp.strftime("%Y.%m")
    rows = conn.execute(
        "SELECT version FROM pack_release WHERE corridor_id = ? AND version LIKE ?",
        (str(corridor_id), f"{prefix}.%"),
    ).fetchall()
    highest = 0
    for row in rows:
        version = str(row[0])
        tail = version.rsplit(".", 1)[-1]
        if tail.isdigit():
            highest = max(highest, int(tail))
    return f"{prefix}.{highest + 1}"
