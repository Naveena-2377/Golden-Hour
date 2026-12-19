"""M1 corridor: curated draft geometry and 1 km directional demand points (FD-9).

Demand point positions are interpolated in UTM zone 44N (EPSG:32644) along the
curated corridor LineString. Official chainage is mapped linearly onto the
curated draft geometry (OSRM-calibrated mainline geometry, not an official NHAI
alignment); OSRM/OSM distance is never treated as official chainage.
Black spots stay NULL unless an official dataset is present under data/raw/.
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from pyproj import Transformer

from ._common import (
    DEFAULT_DB_URL,
    ROOT,
    DataError,
    connection_scope,
    haversine_m,
    normalise_geojson_linestring,
    parse_sqlite_url,
    read_corridor_config,
    validate_demand_points,
)

SCHEMA_PATH = ROOT / "db" / "schema.sql"
DEFAULT_BLACKSPOTS_PATH = ROOT / "data" / "raw" / "blackspots.geojson"
UTM_ZONE_44N = "EPSG:32644"


@contextmanager
def open_database(target: str | os.PathLike[str] | None = None):
    """Yield a configured SQLite connection, bootstrapping the schema if needed."""
    raw = target if target is not None else os.getenv("DATABASE_URL", DEFAULT_DB_URL)
    parse_sqlite_url(raw)
    with connection_scope(raw, require_exists=False) as conn:
        has_schema = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='corridor'"
        ).fetchone()
        if has_schema is None:
            conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        yield conn


def load_corridor_definition(
    config_path: str | os.PathLike[str] | None = None,
) -> dict[str, Any]:
    """Load and validate the curated draft corridor configuration."""
    raw = read_corridor_config(config_path)
    corridor_id = raw.get("id")
    if not isinstance(corridor_id, str) or not corridor_id.strip():
        raise DataError("corridor.id must be a non-empty string")
    name = raw.get("name")
    if not isinstance(name, str) or not name.strip():
        raise DataError("corridor.name must be a non-empty string")
    geometry_file = raw.get("geometry_file")
    if not isinstance(geometry_file, str) or not geometry_file.strip():
        raise DataError("corridor.geometry_file must be a non-empty path")
    try:
        km_min = float(raw.get("km_min"))
        km_max = float(raw.get("km_max"))
    except (TypeError, ValueError) as exc:
        raise DataError("corridor.km_min/km_max must be finite numbers") from exc
    if not (math.isfinite(km_min) and math.isfinite(km_max)):
        raise DataError("corridor.km_min/km_max must be finite numbers")
    if km_max <= km_min:
        raise DataError("corridor.km_max must be greater than km_min")
    dir_labels_raw = raw.get("dir_labels")
    if not isinstance(dir_labels_raw, dict):
        raise DataError("corridor.dir_labels must be a mapping with F and R")
    dir_labels: dict[str, dict[str, str]] = {}
    for direction in ("F", "R"):
        label = dir_labels_raw.get(direction)
        if not isinstance(label, dict):
            raise DataError(f"corridor.dir_labels.{direction} must be a mapping")
        english = label.get("en")
        tamil = label.get("ta", "")
        if not isinstance(english, str) or not isinstance(tamil, str):
            raise DataError(
                f"corridor.dir_labels.{direction}.en/ta must be strings"
            )
        dir_labels[direction] = {"en": english, "ta": tamil}
    highway = raw.get("highway")
    return {
        "id": corridor_id.strip(),
        "name": name.strip(),
        "highway": highway if isinstance(highway, str) else "",
        "km_min": km_min,
        "km_max": km_max,
        "geometry_file": geometry_file.strip(),
        "dir_labels": dir_labels,
    }


def resolve_geometry_path(corridor: Mapping[str, Any]) -> Path:
    path = Path(str(corridor["geometry_file"]))
    if not path.is_absolute():
        path = ROOT / path
    if not path.exists():
        raise DataError(f"corridor geometry file not found: {path}")
    return path


def _integer_kms(km_min: float, km_max: float) -> list[int]:
    start = math.ceil(km_min - 1e-9)
    end = math.floor(km_max + 1e-9)
    if end < start:
        raise DataError("corridor km range contains no integer demand point")
    return list(range(start, end + 1))


def _utm_lengths(points: Sequence[tuple[float, float]]) -> tuple[list[tuple[float, float]], list[float]]:
    transformer = Transformer.from_crs("EPSG:4326", UTM_ZONE_44N, always_xy=True)
    utm: list[tuple[float, float]] = []
    for lon, lat in points:
        east, north = transformer.transform(lon, lat)
        if not (math.isfinite(east) and math.isfinite(north)):
            raise DataError("corridor coordinate cannot be projected to UTM 44N")
        utm.append((east, north))
    cumulative = [0.0]
    for index in range(1, len(utm)):
        x1, y1 = utm[index - 1]
        x2, y2 = utm[index]
        cumulative.append(cumulative[-1] + math.hypot(x2 - x1, y2 - y1))
    if cumulative[-1] <= 0:
        raise DataError("corridor geometry has zero UTM length")
    return utm, cumulative


def _interpolate(
    utm: Sequence[tuple[float, float]],
    cumulative: Sequence[float],
    distance_m: float,
) -> tuple[float, float]:
    total = cumulative[-1]
    target = max(0.0, min(total, distance_m))
    if target >= total:
        return utm[-1]
    lo, hi = 0, len(cumulative) - 1
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if cumulative[mid] <= target:
            lo = mid
        else:
            hi = mid
    span = cumulative[hi] - cumulative[lo]
    fraction = 0.0 if span <= 0 else (target - cumulative[lo]) / span
    x1, y1 = utm[lo]
    x2, y2 = utm[hi]
    return x1 + fraction * (x2 - x1), y1 + fraction * (y2 - y1)


def split_line_utm(
    coords: Sequence[tuple[float, float]],
    km_min: float,
    km_max: float,
    *,
    interval_km: float = 1.0,
) -> list[dict[str, float]]:
    """Return integer-km positions interpolated in UTM 44N at 1 km spacing.

    The LineString is expected to be ordered from km_min toward km_max. The
    position for each integer km is mapped linearly by official chainage
    fraction across the curated draft geometry length.
    """
    if len(coords) < 2:
        raise DataError("corridor geometry needs at least two coordinates")
    if not math.isfinite(interval_km) or interval_km <= 0:
        raise DataError("interval_km must be positive")
    if not (math.isfinite(km_min) and math.isfinite(km_max)) or km_max <= km_min:
        raise DataError("invalid corridor km range")
    utm, cumulative = _utm_lengths(coords)
    total_m = cumulative[-1]
    to_wgs84 = Transformer.from_crs(UTM_ZONE_44N, "EPSG:4326", always_xy=True)
    if abs(interval_km - 1.0) > 1e-9:
        # Only 1 km integer chainage points are part of the FD-9 id contract.
        raise DataError("corridor split interval must be 1 km")
    positions: list[dict[str, float]] = []
    span = km_max - km_min
    for km in _integer_kms(km_min, km_max):
        fraction = (km - km_min) / span
        east, north = _interpolate(utm, cumulative, fraction * total_m)
        lon, lat = to_wgs84.transform(east, north)
        lat_f, lon_f = round(float(lat), 7), round(float(lon), 7)
        positions.append({"km": float(km), "lat": lat_f, "lon": lon_f})
    return positions


def build_demand_points(
    corridor: Mapping[str, Any],
    coords: Sequence[tuple[float, float]],
) -> list[dict[str, Any]]:
    """Build paired F/R FD-9 demand points for every integer km in the corridor."""
    positions = split_line_utm(coords, float(corridor["km_min"]), float(corridor["km_max"]))
    points: list[dict[str, Any]] = []
    for position in positions:
        km = float(position["km"])
        for direction in ("F", "R"):
            points.append(
                {
                    "id": f"P{round(km * 10):04d}{direction}",
                    "corridor_id": corridor["id"],
                    "km": km,
                    "direction": direction,
                    "lat": float(position["lat"]),
                    "lon": float(position["lon"]),
                    "black_spot": None,
                }
            )
    validate_demand_points(points, corridor)
    return points


def load_black_spots(path: str | os.PathLike[str] | None = None) -> list[dict[str, Any]]:
    """Load official black-spot point features if a dataset has been supplied.

    No dataset is currently present, so this returns an empty list; M1 does not
    invent black-spot claims.
    """
    target = Path(path) if path is not None else DEFAULT_BLACKSPOTS_PATH
    if not target.exists():
        return []
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DataError(f"cannot read black-spot dataset {target}: {exc}") from exc
    if not isinstance(data, dict) or data.get("type") != "FeatureCollection":
        raise DataError("black-spot dataset must be a GeoJSON FeatureCollection")
    features = data.get("features")
    if not isinstance(features, list):
        raise DataError("black-spot FeatureCollection has no features list")
    spots: list[dict[str, Any]] = []
    for index, feature in enumerate(features):
        if not isinstance(feature, dict):
            raise DataError(f"black-spot feature {index} must be an object")
        geometry = feature.get("geometry")
        properties = feature.get("properties") or {}
        if not isinstance(geometry, dict) or geometry.get("type") != "Point":
            raise DataError(f"black-spot feature {index} must be a Point")
        coords = geometry.get("coordinates")
        if not isinstance(coords, (list, tuple)) or len(coords) < 2:
            raise DataError(f"black-spot feature {index} has invalid coordinates")
        try:
            lon = float(coords[0])
            lat = float(coords[1])
        except (TypeError, ValueError) as exc:
            raise DataError(f"black-spot feature {index} has invalid coordinates") from exc
        if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
            raise DataError(f"black-spot feature {index} coordinates out of range")
        label = None
        if isinstance(properties, dict):
            label = properties.get("label") or properties.get("name") or properties.get("id")
        spots.append(
            {
                "lat": lat,
                "lon": lon,
                "label": str(label) if label is not None else None,
            }
        )
    return spots


def snap_black_spots(
    demand_points: Iterable[Mapping[str, Any]],
    black_spots: Iterable[Mapping[str, Any]],
    *,
    max_m: float = 500.0,
) -> dict[str, str]:
    """Map demand point ids to nearby official black-spot labels within max_m."""
    if not math.isfinite(max_m) or max_m <= 0:
        raise DataError("max_m must be a positive finite number")
    spots = list(black_spots)
    if not spots:
        return {}
    result: dict[str, str] = {}
    for point in demand_points:
        best_distance = None
        best_label = None
        for spot in spots:
            distance = haversine_m(
                float(point["lon"]), float(point["lat"]),
                float(spot["lon"]), float(spot["lat"]),
            )
            if distance <= max_m and (best_distance is None or distance < best_distance):
                best_distance = distance
                label = spot.get("label")
                best_label = str(label) if label is not None else "official_black_spot"
        if best_label is not None:
            result[str(point["id"])] = best_label
    return result


def upsert_corridor(
    conn: sqlite3.Connection,
    corridor: Mapping[str, Any],
    geojson_text: str,
) -> None:
    labels = corridor["dir_labels"]
    conn.execute(
        """
        INSERT INTO corridor (
            id, name, highway, km_min, km_max,
            dir_label_f_en, dir_label_f_ta, dir_label_r_en, dir_label_r_ta, geojson
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            highway = excluded.highway,
            km_min = excluded.km_min,
            km_max = excluded.km_max,
            dir_label_f_en = excluded.dir_label_f_en,
            dir_label_f_ta = excluded.dir_label_f_ta,
            dir_label_r_en = excluded.dir_label_r_en,
            dir_label_r_ta = excluded.dir_label_r_ta,
            geojson = excluded.geojson
        """,
        (
            corridor["id"],
            corridor["name"],
            corridor["highway"],
            float(corridor["km_min"]),
            float(corridor["km_max"]),
            labels["F"]["en"],
            labels["F"]["ta"],
            labels["R"]["en"],
            labels["R"]["ta"],
            geojson_text,
        ),
    )


def upsert_demand_points(
    conn: sqlite3.Connection,
    corridor_id: str,
    points: Sequence[Mapping[str, Any]],
) -> int:
    """Idempotently upsert demand points; stale unreferenced points are removed."""
    ids = [str(point["id"]) for point in points]
    if len(ids) != len(set(ids)):
        raise DataError("duplicate demand point ids")
    conn.executemany(
        """
        INSERT INTO demand_point (id, corridor_id, km, direction, lat, lon, black_spot)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            corridor_id = excluded.corridor_id,
            km = excluded.km,
            direction = excluded.direction,
            lat = excluded.lat,
            lon = excluded.lon,
            black_spot = excluded.black_spot
        """,
        [
            (
                str(point["id"]),
                corridor_id,
                float(point["km"]),
                str(point["direction"]),
                float(point["lat"]),
                float(point["lon"]),
                point.get("black_spot"),
            )
            for point in points
        ],
    )
    placeholders = ",".join("?" for _ in ids)
    conn.execute(
        f"""
        DELETE FROM demand_point
        WHERE corridor_id = ? AND id NOT IN ({placeholders})
          AND id NOT IN (SELECT from_id FROM travel)
          AND id NOT IN (SELECT demand_point_id FROM gap_result)
        """,
        [corridor_id, *ids],
    )
    return len(points)


def main() -> int:
    corridor = load_corridor_definition()
    geometry_path = resolve_geometry_path(corridor)
    geojson_text = geometry_path.read_text(encoding="utf-8")
    coords = normalise_geojson_linestring(geojson_text)
    points = build_demand_points(corridor, coords)
    black_spots = load_black_spots()
    if black_spots:
        matches = snap_black_spots(points, black_spots, max_m=500.0)
        for point in points:
            point["black_spot"] = matches.get(point["id"])
    validate_demand_points(points, corridor)
    with open_database() as conn:
        with conn:
            upsert_corridor(conn, corridor, geojson_text)
            count = upsert_demand_points(conn, corridor["id"], points)
        corridor_row = conn.execute(
            "SELECT COUNT(*) AS n FROM demand_point WHERE corridor_id = ?",
            (corridor["id"],),
        ).fetchone()
    black_note = (
        f"black_spots_snapped={sum(1 for p in points if p['black_spot'])}"
        if black_spots
        else "no official black-spot dataset; black_spot=NULL"
    )
    print(
        f"corridor: {corridor['id']} ({corridor['name']}) "
        f"km={corridor['km_min']:g}-{corridor['km_max']:g} "
        f"demand_points={count} (stored={corridor_row['n']}) "
        f"utm={UTM_ZONE_44N} {black_note}"
    )
    return 0
