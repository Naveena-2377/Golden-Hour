"""Statewide road-time grid over the release hospitals (WS6).

This is a *mock-rule* overview, not a clinical gap analysis.

Rule (MOCK RULE, NOT CLINICAL)::

    gap_min(point) = OSRM base road minutes from the grid point to the nearest
                     release hospital that has coordinates and routes to it.

No designation, capability or emergency-service filter is applied, because no
approved emergency-service designation field exists in the release.  The
corridor analysis in ``pipeline/gap.py`` remains the only place with a
(restricted, unapproved) destination rule.

Rules enforced here:

* Every number comes from OSRM ``/table``.  No straight-line or haversine
  fallback exists.  If OSRM is unreachable or returns a non-``Ok`` response the
  run raises :class:`RoutingError` and writes nothing.
* A grid point more than ``MAX_SOURCE_SNAP_M`` from the road network is
  reported as ``off_network`` and excluded from statistics (it is not given a
  time).  A hospital snapped further than ``MAX_DESTINATION_SNAP_M`` is excluded
  as a destination and counted in the metadata.
* A point whose hospitals are all unreachable is ``no_route`` (time ``null``);
  it is never treated as zero.
* Output is labelled ``MOCK RULE, NOT CLINICAL`` and carries the dataset
  version, demo flag and hospital coordinate verification counts.
"""

from __future__ import annotations

import json
import math
import sqlite3
import statistics
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from ._common import RoutingError, utc_now
from .routing import OSRMTableClient, build_table_url

RULE_ID = "statewide-nearest-hospital-mock-v0"
RULE_LABEL = "MOCK RULE, NOT CLINICAL"
RULE_DESCRIPTION = (
    "Minutes from each grid point to the nearest release hospital with coordinates "
    "(OSRM car-profile base duration). No designation or capability filter. "
    "Clinical rules are not approved."
)
CLINICAL_STATUS = "not_approved"

# Tamil Nadu bounding box (lat_min, lat_max, lon_min, lon_max). This is only the search window for the grid.
# The grid is masked to the state polygon (Natural Earth admin-1, IN-TN) by ``boundary_path``; the build script
# passes it by default, so points outside the state are never written.
TN_BBOX: tuple[float, float, float, float] = (8.0, 13.6, 76.2, 80.4)
DEFAULT_SPACING_DEG = 0.1  # about 11 km between grid centres (see docs/v2/12_OSRM.md)
MAX_SOURCE_SNAP_M = 1000.0
MAX_DESTINATION_SNAP_M = 5000.0
TABLE_CHUNK = 50  # sources and destinations per OSRM request (max_locations 100)
THRESHOLDS_MIN = (10, 20, 30)
COORD_PRECISION = 6
SUMMARY_ROUND = 1
EARTH_KM_PER_DEG_LAT = 111.32


# ---------------------------------------------------------------------------
# Hospitals


def load_release_hospitals(db_path: str | Path) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read hospitals with coordinates and release metadata from a v2 release DB.

    Opened read-only.  Returns ``(hospitals, release)`` where ``release`` holds
    dataset_version, demo, synthetic and coordinate verification counts.
    """
    path = Path(db_path)
    if not path.is_file():
        raise RoutingError(f"release database not found: {path.name}")
    uri = f"{path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        release_row = conn.execute(
            "SELECT dataset_version, demo, synthetic FROM v2_dataset_release LIMIT 1"
        ).fetchone()
        if release_row is None:
            raise RoutingError("release database has no v2_dataset_release row")
        rows = conn.execute(
            "SELECT hospital_id, name_en, lat, lon, coordinates_verified, ownership "
            "FROM v2_hospital WHERE lat IS NOT NULL AND lon IS NOT NULL "
            "ORDER BY hospital_id"
        ).fetchall()
    finally:
        conn.close()
    hospitals = [
        {
            "id": row["hospital_id"],
            "name": row["name_en"],
            "lat": float(row["lat"]),
            "lon": float(row["lon"]),
            "coordinates_verified": bool(row["coordinates_verified"]),
            "ownership": row["ownership"],
        }
        for row in rows
    ]
    verified = sum(1 for h in hospitals if h["coordinates_verified"])
    release = {
        "dataset_version": release_row["dataset_version"],
        "demo": bool(release_row["demo"]),
        "synthetic": bool(release_row["synthetic"]),
        "hospitals_with_coordinates": len(hospitals),
        "coordinates_verified": verified,
        "coordinates_unverified": len(hospitals) - verified,
    }
    return hospitals, release


# ---------------------------------------------------------------------------
# Grid and optional mask


def build_grid(
    bbox: tuple[float, float, float, float] = TN_BBOX,
    spacing_deg: float = DEFAULT_SPACING_DEG,
    inside: Callable[[float, float], bool] | None = None,
) -> list[dict[str, float | str]]:
    """Return grid cell centres ``{id, lat, lon}`` over a bounding box.

    Index-based stepping avoids float drift.  ``inside`` optionally filters the
    centres (for example with :func:`load_boundary_polygons`).
    """
    if not (isinstance(spacing_deg, (int, float)) and spacing_deg > 0):
        raise RoutingError("spacing_deg must be a positive number")
    lat_min, lat_max, lon_min, lon_max = bbox
    if lat_min >= lat_max or lon_min >= lon_max:
        raise RoutingError("invalid bounding box")
    n_lat = int(math.floor((lat_max - lat_min) / spacing_deg + 1e-9)) + 1
    n_lon = int(math.floor((lon_max - lon_min) / spacing_deg + 1e-9)) + 1
    cells: list[dict[str, float | str]] = []
    for i in range(n_lat):
        lat = round(lat_min + i * spacing_deg, COORD_PRECISION)
        for j in range(n_lon):
            lon = round(lon_min + j * spacing_deg, COORD_PRECISION)
            if inside is not None and not inside(lat, lon):
                continue
            cells.append({"id": f"g{i:03d}_{j:03d}", "lat": lat, "lon": lon})
    return cells


def cell_area_km2(lat: float, spacing_deg: float) -> float:
    """Approximate area of one grid cell centred on ``lat`` (km^2)."""
    side_lat = spacing_deg * EARTH_KM_PER_DEG_LAT
    side_lon = side_lat * math.cos(math.radians(lat))
    return side_lat * side_lon


def load_boundary_polygons(path: str | Path) -> list[list[tuple[float, float]]]:
    """Read every ring (lon, lat) from a GeoJSON Polygon/MultiPolygon file: outer rings and holes.

    Holes are kept so that point_in_rings (even-odd) excludes enclaves such as a separately administered
    territory inside the state. Each polygon's outer ring comes first, then its holes.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    geometries: list[Mapping[str, Any]] = []
    if data.get("type") == "FeatureCollection":
        geometries = [f["geometry"] for f in data.get("features", []) if f.get("geometry")]
    elif data.get("type") == "Feature":
        geometries = [data["geometry"]]
    else:
        geometries = [data]
    rings: list[list[tuple[float, float]]] = []
    for geom in geometries:
        if geom.get("type") == "Polygon":
            polys = [geom["coordinates"]]
        elif geom.get("type") == "MultiPolygon":
            polys = geom["coordinates"]
        else:
            raise RoutingError("boundary file must contain Polygon or MultiPolygon geometry")
        for poly in polys:
            for ring in poly:
                rings.append([(float(x), float(y)) for x, y in ring])
    if not rings:
        raise RoutingError("boundary file has no polygon rings")
    return rings


def point_in_rings(lat: float, lon: float, rings: Iterable[Sequence[tuple[float, float]]]) -> bool:
    """Ray-casting test against outer rings (lon, lat order)."""
    inside = False
    for ring in rings:
        n = len(ring)
        j = n - 1
        for i in range(n):
            xi, yi = ring[i]
            xj, yj = ring[j]
            if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
                inside = not inside
            j = i
    return inside


# ---------------------------------------------------------------------------
# OSRM table with per-waypoint snap checks


def _snap_m(waypoint: Any, name: str) -> float:
    if not isinstance(waypoint, dict):
        raise RoutingError(f"OSRM response is missing {name} waypoint")
    distance = waypoint.get("distance")
    if isinstance(distance, bool) or not isinstance(distance, (int, float)) or not math.isfinite(distance):
        raise RoutingError(f"OSRM {name} waypoint has no snap distance")
    return float(distance)


def _table_chunk(
    client: OSRMTableClient,
    sources: list[dict[str, float | str]],
    destinations: list[dict[str, float | str]],
) -> tuple[list[list[tuple[float, float] | None]], list[float], list[float]]:
    """One OSRM ``/table`` call. Returns matrix, source snap and destination snap (m)."""
    coords = [{"lat": float(s["lat"]), "lon": float(s["lon"])} for s in sources]
    coords += [{"lat": float(d["lat"]), "lon": float(d["lon"])} for d in destinations]
    url = build_table_url(
        client.base_url,
        coords,
        list(range(len(sources))),
        list(range(len(sources), len(coords))),
    )
    response = client._request_json(url)  # bounded retries; raises RoutingError
    src_coords = [coords[i] for i in range(len(sources))]
    dst_coords = coords[len(sources):]
    # Snap checks are applied per point by the caller, so the client-level limit is off here.
    matrix = client._validate_matrix_response(response, src_coords, dst_coords)
    src_snap = [_snap_m(w, f"sources[{i}]") for i, w in enumerate(response["sources"])]
    dst_snap = [_snap_m(w, f"destinations[{i}]") for i, w in enumerate(response["destinations"])]
    return matrix, src_snap, dst_snap


def compute_statewide_grid(
    cells: Sequence[Mapping[str, float | str]],
    hospitals: Sequence[Mapping[str, Any]],
    *,
    osrm_url: str,
    spacing_deg: float = DEFAULT_SPACING_DEG,
    timeout: float = 10.0,
    transport: Callable[[str, float], dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """Return one result per grid cell, and the number of hospitals excluded for snapping.

    Raises :class:`RoutingError` on any OSRM failure.  Never falls back to a
    straight-line distance.
    """
    if not hospitals:
        raise RoutingError("no hospitals with coordinates to route to")
    client = OSRMTableClient(
        osrm_url,
        timeout=timeout,
        max_retries=2,
        retry_backoff_s=0.5,
        max_locations=2 * TABLE_CHUNK,
        max_snap_distance_m=None,
        transport=transport,
    )
    dest_list = [dict(h) for h in hospitals]
    dest_usable: list[bool] = [True] * len(dest_list)
    best: list[tuple[float, float, int] | None] = [None] * len(cells)
    src_snap_all: list[float] = [0.0] * len(cells)

    for s0 in range(0, len(cells), TABLE_CHUNK):
        src_chunk = list(cells[s0 : s0 + TABLE_CHUNK])
        for d0 in range(0, len(dest_list), TABLE_CHUNK):
            dst_chunk = dest_list[d0 : d0 + TABLE_CHUNK]
            matrix, src_snap, dst_snap = _table_chunk(client, src_chunk, dst_chunk)
            for k, dsnap in enumerate(dst_snap):
                if dsnap > MAX_DESTINATION_SNAP_M:
                    dest_usable[d0 + k] = False
            for i, ssnap in enumerate(src_snap):
                src_snap_all[s0 + i] = ssnap
                if ssnap > MAX_SOURCE_SNAP_M:
                    continue
                for k, cell in enumerate(matrix[i]):
                    if cell is None or not dest_usable[d0 + k]:
                        continue
                    seconds, metres = cell
                    candidate = (seconds, metres, d0 + k)
                    current = best[s0 + i]
                    if current is None or candidate < current:
                        best[s0 + i] = candidate

    results: list[dict[str, Any]] = []
    for idx, cell in enumerate(cells):
        snap = src_snap_all[idx]
        base = {
            "point_id": cell["id"],
            "lat": cell["lat"],
            "lon": cell["lon"],
            "source_snap_m": round(snap, 1),
        }
        if snap > MAX_SOURCE_SNAP_M:
            results.append({**base, "status": "off_network", "minutes": None, "metres": None,
                            "hospital_id": None, "hospital_name": None})
            continue
        choice = best[idx]
        if choice is None:
            results.append({**base, "status": "no_route", "minutes": None, "metres": None,
                            "hospital_id": None, "hospital_name": None})
            continue
        seconds, metres, d_index = choice
        hospital = dest_list[d_index]
        results.append({
            **base,
            "status": "evaluated",
            "minutes": round(seconds / 60.0, SUMMARY_ROUND),
            "seconds": round(seconds, 1),
            "metres": int(round(metres)),
            "hospital_id": hospital["id"],
            "hospital_name": hospital["name"],
        })
    excluded = sum(1 for usable in dest_usable if not usable)
    return results, excluded


# ---------------------------------------------------------------------------
# Summary and collection


def summarise_statewide(
    results: Sequence[Mapping[str, Any]], spacing_deg: float
) -> dict[str, Any]:
    """Summary over evaluated points only. Off-network and no-route points are counted, not timed."""
    evaluated = [r for r in results if r["status"] == "evaluated"]
    minutes = [float(r["minutes"]) for r in evaluated]
    areas = [cell_area_km2(float(r["lat"]), spacing_deg) for r in evaluated]
    summary: dict[str, Any] = {
        "total_points": len(results),
        "evaluated_points": len(evaluated),
        "off_network_points": sum(1 for r in results if r["status"] == "off_network"),
        "no_route_points": sum(1 for r in results if r["status"] == "no_route"),
        "median_min": round(statistics.median(minutes), SUMMARY_ROUND) if minutes else None,
        "worst_min": max(minutes) if minutes else None,
        "evaluated_area_km2": round(sum(areas), 1),
    }
    for threshold in THRESHOLDS_MIN:
        over = [a for a, m in zip(areas, minutes) if m > threshold]
        summary[f"area_km2_over_{threshold}_min"] = round(sum(over), 1)
        summary[f"share_over_{threshold}_min"] = (
            round(len(over) / len(minutes), 4) if minutes else None
        )
    return summary


def build_collection(
    results: Sequence[Mapping[str, Any]],
    *,
    release: Mapping[str, Any],
    hospitals_total: int,
    hospitals_excluded_unsnapped: int,
    osrm_url: str,
    spacing_deg: float,
    bbox: tuple[float, float, float, float],
    mask_label: str,
    osm_snapshot_date: str | None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Assemble the labelled GeoJSON FeatureCollection with summary and meta."""
    summary = summarise_statewide(results, spacing_deg)
    features = []
    for r in results:
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
            "properties": {
                "point_id": r["point_id"],
                "status": r["status"],
                "minutes": r["minutes"],
                "metres": r["metres"],
                "hospital_id": r["hospital_id"],
                "hospital_name": r["hospital_name"],
                "source_snap_m": r["source_snap_m"],
                "rule_label": RULE_LABEL,
            },
        })
    timestamp = generated_at or utc_now().isoformat()
    return {
        "type": "FeatureCollection",
        "label": RULE_LABEL,
        "meta": {
            "scope": "statewide",
            "rule_id": RULE_ID,
            "rule_label": RULE_LABEL,
            "rule_description": RULE_DESCRIPTION,
            "clinical_status": CLINICAL_STATUS,
            "generated_at": timestamp,
            "dataset_version": release["dataset_version"],
            "demo_release": bool(release["demo"]),
            "synthetic": bool(release["synthetic"]),
            "hospitals": {
                "with_coordinates": hospitals_total,
                "excluded_unsnapped": hospitals_excluded_unsnapped,
                "coordinates_verified": release["coordinates_verified"],
                "coordinates_unverified": release["coordinates_unverified"],
            },
            "grid": {
                "spacing_deg": spacing_deg,
                "approx_spacing_km": round(spacing_deg * EARTH_KM_PER_DEG_LAT, 1),
                "bbox": list(bbox),
                "mask": mask_label,
            },
            "routing": {
                "engine": "osrm",
                "profile": "driving",
                "osrm_base_url": osrm_url,
                "osm_snapshot_date": osm_snapshot_date,
                "estimate": True,
                "time_basis": "OSRM base car-profile duration; no day/night multiplier applied",
                "max_source_snap_m": MAX_SOURCE_SNAP_M,
                "max_destination_snap_m": MAX_DESTINATION_SNAP_M,
            },
        },
        "summary": summary,
        "features": features,
    }


def write_statewide_outputs(collection: Mapping[str, Any], out_dir: str | Path) -> dict[str, Path]:
    """Write ``statewide_gaps.geojson`` and ``summary.json`` under ``out_dir`` (local output only)."""
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    geo_path = directory / "statewide_gaps.geojson"
    summary_path = directory / "summary.json"
    geo_path.write_text(json.dumps(collection, ensure_ascii=False, indent=1), encoding="utf-8")
    summary_path.write_text(
        json.dumps({"label": RULE_LABEL, "meta": collection["meta"], "summary": collection["summary"]},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {"geojson": geo_path, "summary": summary_path}


def run_statewide_gap(
    release_db: str | Path,
    out_dir: str | Path,
    *,
    osrm_url: str,
    spacing_deg: float = DEFAULT_SPACING_DEG,
    boundary_path: str | Path | None = None,
    osm_snapshot_date: str | None = None,
    transport: Callable[[str, float], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """End-to-end run: release hospitals, grid, OSRM table, labelled output files."""
    hospitals, release = load_release_hospitals(release_db)
    if release["synthetic"]:
        raise RoutingError("refusing to run statewide gaps on a synthetic release")
    inside = None
    mask_label = "none (bounding box only; no authoritative boundary supplied)"
    if boundary_path is not None:
        rings = load_boundary_polygons(boundary_path)
        inside = lambda lat, lon: point_in_rings(lat, lon, rings)  # noqa: E731
        mask_label = f"file:{Path(boundary_path).name}"
    cells = build_grid(TN_BBOX, spacing_deg, inside)
    if not cells:
        raise RoutingError("grid is empty after masking")
    results, excluded = compute_statewide_grid(
        cells, hospitals, osrm_url=osrm_url, spacing_deg=spacing_deg, transport=transport
    )
    collection = build_collection(
        results,
        release=release,
        hospitals_total=len(hospitals),
        hospitals_excluded_unsnapped=excluded,
        osrm_url=osrm_url,
        spacing_deg=spacing_deg,
        bbox=TN_BBOX,
        mask_label=mask_label,
        osm_snapshot_date=osm_snapshot_date,
    )
    paths = write_statewide_outputs(collection, out_dir)
    return {"summary": collection["summary"], "paths": {k: str(v) for k, v in paths.items()}}
