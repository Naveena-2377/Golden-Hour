"""Direction-aware OSRM routing matrix builder (M2-02).

Computes base road times and distances for every demand point -> hospital and
hospital -> hospital pair, validates OSRM responses and stores a complete run
in ``run``, ``travel`` and ``hospital_travel``. Inputs and previous runs are
never mutated.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import sqlite3
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import date, datetime
from typing import Any
from urllib.parse import urlencode

from ._common import (
    DataError,
    RoutingError,
    RoutingValidationError,
    connection_scope,
    haversine_m,
    initial_bearing_deg,
    iso_utc,
    load_corridor,
    load_demand_points,
    load_hospitals,
    load_rules,
    load_speeds_config,
    normalise_geojson_linestring,
    prepare_corridor_geometry,
    project_point_to_polyline,
    require_finite_number,
    require_non_negative_number,
    require_positive_number,
    round_half_away,
    utc_now,
    validate_demand_points,
    validate_lat_lon,
)

DEFAULT_OSRM_URL = "http://localhost:5000"
OSRM_PROFILE = "driving"


class _TransientRequestError(Exception):
    pass


class _PermanentRequestError(Exception):
    pass


def _format_coord(lon: float, lat: float) -> str:
    return f"{lon:.6f},{lat:.6f}"


def build_table_url(
    base_url: str,
    coordinates: list[dict[str, float]],
    source_indices: list[int],
    destination_indices: list[int],
    bearings: list[float | None] | None = None,
    *,
    bearing_range: int = 90,
) -> str:
    """Build an OSRM Table API URL with sources, destinations and bearings."""
    if not coordinates:
        raise RoutingError("OSRM table request needs at least one coordinate")
    base = base_url.rstrip("/")
    coord_text = ";".join(
        _format_coord(
            require_finite_number(item["lon"], "longitude"),
            require_finite_number(item["lat"], "latitude"),
        )
        for item in coordinates
    )
    params: dict[str, str] = {
        "annotations": "duration,distance",
        "sources": ";".join(str(index) for index in source_indices),
        "destinations": ";".join(str(index) for index in destination_indices),
    }
    if bearings is not None and any(value is not None for value in bearings):
        if len(bearings) != len(coordinates):
            raise RoutingError("bearing count must match coordinate count")
        parts: list[str] = []
        for bearing in bearings:
            if bearing is None:
                parts.append("")
            else:
                value = round(float(bearing)) % 360
                parts.append(f"{value},{int(bearing_range)}")
        params["bearings"] = ";".join(parts)
    query = urlencode(params, safe=";,")
    return f"{base}/table/v1/{OSRM_PROFILE}/{coord_text}?{query}"


def _validate_waypoint(
    waypoint: Any,
    input_coord: dict[str, float],
    name: str,
    max_snap_distance_m: float | None,
) -> None:
    if not isinstance(waypoint, dict):
        raise RoutingError(f"OSRM response is missing snapped {name} waypoint")
    location = waypoint.get("location")
    if not isinstance(location, (list, tuple)) or len(location) < 2:
        raise RoutingError(f"OSRM {name} waypoint has no snapped location")
    try:
        snapped_lat, snapped_lon = validate_lat_lon(
            location[1], location[0], f"OSRM {name} snapped location"
        )
    except DataError as exc:
        raise RoutingError(str(exc)) from exc
    computed_distance = haversine_m(
        input_coord["lon"], input_coord["lat"], snapped_lon, snapped_lat
    )
    reported = waypoint.get("distance", computed_distance)
    reported_distance = require_non_negative_number(
        reported, f"OSRM {name} snap distance"
    )
    if (
        max_snap_distance_m is not None
        and (reported_distance > max_snap_distance_m or computed_distance > max_snap_distance_m)
    ):
        raise RoutingError(
            f"OSRM {name} snapped {max(reported_distance, computed_distance):.0f} m "
            f"from input (limit {max_snap_distance_m} m)"
        )


class OSRMTableClient:
    """Small OSRM Table API client with batching, validation and bounded retries."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        timeout: float = 10.0,
        max_retries: int = 2,
        retry_backoff_s: float = 0.5,
        max_locations: int = 100,
        max_snap_distance_m: float | None = 5000.0,
        bearing_range: int = 90,
        transport: Callable[[str, float], dict[str, Any]] | None = None,
    ) -> None:
        self.base_url = (base_url or DEFAULT_OSRM_URL).rstrip("/")
        self.timeout = require_positive_number(timeout, "OSRM timeout")
        if isinstance(max_retries, bool) or not isinstance(max_retries, int) or max_retries < 0:
            raise RoutingError("OSRM max_retries must be a non-negative integer")
        if isinstance(max_locations, bool) or not isinstance(max_locations, int) or max_locations < 2:
            raise RoutingError("OSRM max_locations must be an integer >= 2")
        if isinstance(bearing_range, bool) or not isinstance(bearing_range, int) or not 0 <= bearing_range <= 180:
            raise RoutingError("OSRM bearing_range must be an integer 0..180")
        self.max_retries = max_retries
        self.retry_backoff_s = require_non_negative_number(
            retry_backoff_s, "OSRM retry_backoff_s"
        )
        self.max_locations = max_locations
        self.max_snap_distance_m = (
            None
            if max_snap_distance_m is None
            else require_positive_number(max_snap_distance_m, "OSRM max_snap_distance_m")
        )
        self.bearing_range = bearing_range
        self.transport = transport
        self._stats: dict[str, int] = {}
        self.reset_stats()

    def reset_stats(self) -> None:
        """Reset request metrics collected across future :meth:`matrix` calls."""
        self._stats = {
            "batches_total": 0,
            "batches_succeeded": 0,
            "batches_failed": 0,
            "http_request_attempts": 0,
            "retries": 0,
            "cells_requested": 0,
            "cells_unreachable": 0,
        }

    def stats(self) -> dict[str, int]:
        """Return a copy of cumulative request metrics (safe, no coordinates)."""
        return dict(self._stats)

    def _request_once(self, url: str) -> dict[str, Any]:
        if self.transport is not None:
            try:
                response = self.transport(url, self.timeout)
            except (
                urllib.error.URLError,
                TimeoutError,
                ConnectionError,
                OSError,
            ) as exc:
                raise _TransientRequestError(f"OSRM request failed: {exc}") from exc
            if not isinstance(response, dict):
                raise RoutingError("OSRM transport must return a JSON object")
            return response
        request = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                status = getattr(response, "status", 200)
                body = response.read()
        except urllib.error.HTTPError as exc:
            status = exc.code
            detail = ""
            with contextlib.suppress(Exception):
                detail = exc.read().decode("utf-8", errors="replace")
            if status == 429 or 500 <= status <= 599:
                raise _TransientRequestError(
                    f"OSRM HTTP {status}: {detail[:200]}"
                ) from exc
            raise _PermanentRequestError(
                f"OSRM HTTP {status}: {detail[:200]}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            raise _TransientRequestError(f"OSRM request failed: {exc}") from exc
        if status != 200:
            message = f"OSRM HTTP {status}"
            if status == 429 or 500 <= status <= 599:
                raise _TransientRequestError(message)
            raise _PermanentRequestError(message)
        try:
            parsed = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise RoutingError("OSRM returned invalid JSON") from exc
        if not isinstance(parsed, dict):
            raise RoutingError("OSRM returned a non-object JSON response")
        return parsed

    def _request_json(self, url: str) -> dict[str, Any]:
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            if attempt > 0:
                self._stats["retries"] += 1
            self._stats["http_request_attempts"] += 1
            try:
                return self._request_once(url)
            except _PermanentRequestError as exc:
                raise RoutingError(str(exc)) from exc
            except (_TransientRequestError, TimeoutError, ConnectionError) as exc:
                last_error = exc
                if attempt >= self.max_retries:
                    break
                if self.retry_backoff_s:
                    time.sleep(self.retry_backoff_s * (2**attempt))
        raise RoutingError(f"OSRM request failed after retries: {last_error}")

    def _validate_matrix_response(
        self,
        response: dict[str, Any],
        source_coords: list[dict[str, float]],
        destination_coords: list[dict[str, float]],
    ) -> list[list[tuple[float, float] | None]]:
        code = response.get("code")
        if code != "Ok":
            message = response.get("message") or ""
            raise RoutingError(f"OSRM returned code {code!r}: {message}".rstrip(": "))
        durations = response.get("durations")
        distances = response.get("distances")
        if not isinstance(durations, list) or not isinstance(distances, list):
            raise RoutingError("OSRM table response must include durations and distances")
        n_src, n_dst = len(source_coords), len(destination_coords)
        if len(durations) != n_src or len(distances) != n_src:
            raise RoutingError(
                f"OSRM table row count mismatch: expected {n_src}, got "
                f"{len(durations)} durations and {len(distances)} distances"
            )
        for row in durations + distances:
            if not isinstance(row, list) or len(row) != n_dst:
                raise RoutingError(
                    f"OSRM table column count mismatch: expected {n_dst}"
                )
        for key, expected, coords in (
            ("sources", n_src, source_coords),
            ("destinations", n_dst, destination_coords),
        ):
            waypoints = response.get(key)
            if not isinstance(waypoints, list) or len(waypoints) != expected:
                raise RoutingError(f"OSRM response must include {expected} {key} waypoints")
            for index, waypoint in enumerate(waypoints):
                _validate_waypoint(
                    waypoint,
                    coords[index],
                    f"{key}[{index}]",
                    self.max_snap_distance_m,
                )
        matrix: list[list[tuple[float, float] | None]] = []
        for row_index in range(n_src):
            row: list[tuple[float, float] | None] = []
            for col_index in range(n_dst):
                duration = durations[row_index][col_index]
                distance = distances[row_index][col_index]
                if duration is None or distance is None:
                    if duration is None and distance is None:
                        row.append(None)
                        continue
                    raise RoutingError(
                        "OSRM table entry has only one of duration/distance"
                    )
                try:
                    duration_f = require_non_negative_number(
                        duration, "OSRM duration"
                    )
                    distance_f = require_non_negative_number(
                        distance, "OSRM distance"
                    )
                except DataError as exc:
                    raise RoutingError(str(exc)) from exc
                row.append((duration_f, distance_f))
            matrix.append(row)
        return matrix

    def matrix(
        self,
        sources: list[dict[str, float]],
        destinations: list[dict[str, float]],
        *,
        bearings: list[float | None] | None = None,
    ) -> list[list[tuple[float, float] | None]]:
        """Return durations/distances between all ordered source/destination pairs."""
        if bearings is not None and len(bearings) != len(sources):
            raise RoutingError("bearing list must match source count")
        if not sources:
            return []
        if not destinations:
            return [[] for _ in sources]
        for index, item in enumerate(sources + destinations):
            try:
                validate_lat_lon(item.get("lat"), item.get("lon"), f"coordinate {index}")
            except DataError as exc:
                raise RoutingError(str(exc)) from exc

        result: list[list[tuple[float, float] | None]] = [
            [None for _ in destinations] for _ in sources
        ]
        # Split sources and destinations so every request stays within
        # max_locations, including odd limits (e.g. 5 -> 2 + 3).
        src_chunk_size = max(1, min(len(sources), self.max_locations // 2))
        dst_chunk_size = max(1, self.max_locations - src_chunk_size)
        for src_start in range(0, len(sources), src_chunk_size):
            src_chunk = sources[src_start : src_start + src_chunk_size]
            bearing_chunk = (
                bearings[src_start : src_start + src_chunk_size]
                if bearings is not None
                else [None] * len(src_chunk)
            )
            for dst_start in range(0, len(destinations), dst_chunk_size):
                dst_chunk = destinations[dst_start : dst_start + dst_chunk_size]
                if len(src_chunk) + len(dst_chunk) > self.max_locations:
                    # A single chunk combination should not exceed the limit;
                    # split sources further if an unusual max_locations is used.
                    raise RoutingError("internal OSRM batch exceeded max_locations")
                coordinates = list(src_chunk) + list(dst_chunk)
                source_indices = list(range(len(src_chunk)))
                destination_indices = list(
                    range(len(src_chunk), len(src_chunk) + len(dst_chunk))
                )
                query_bearings: list[float | None] | None = None
                if any(value is not None for value in bearing_chunk):
                    query_bearings = list(bearing_chunk) + [None] * len(dst_chunk)
                url = build_table_url(
                    self.base_url,
                    coordinates,
                    source_indices,
                    destination_indices,
                    query_bearings,
                    bearing_range=self.bearing_range,
                )
                self._stats["batches_total"] += 1
                self._stats["cells_requested"] += len(src_chunk) * len(dst_chunk)
                try:
                    response = self._request_json(url)
                    chunk_matrix = self._validate_matrix_response(
                        response, src_chunk, dst_chunk
                    )
                except Exception:
                    self._stats["batches_failed"] += 1
                    raise
                self._stats["batches_succeeded"] += 1
                self._stats["cells_unreachable"] += sum(
                    1 for row in chunk_matrix for cell in row if cell is None
                )
                for local_i, src_index in enumerate(
                    range(src_start, src_start + len(src_chunk))
                ):
                    for local_j, dst_index in enumerate(
                        range(dst_start, dst_start + len(dst_chunk))
                    ):
                        result[src_index][dst_index] = chunk_matrix[local_i][local_j]
        return result


def _corridor_tangent_bearing(
    lon: float,
    lat: float,
    coords: list[tuple[float, float]],
    cumulative: list[float],
) -> float:
    projection = project_point_to_polyline(lon, lat, coords, cumulative)
    segment = int(projection["segment"])
    if segment >= len(coords) - 1:
        segment = len(coords) - 2
    lon1, lat1 = coords[segment]
    lon2, lat2 = coords[segment + 1]
    if haversine_m(lon1, lat1, lon2, lat2) <= 1e-9:
        # Skip zero-length geometry segments.
        for index in range(len(coords) - 1):
            a_lon, a_lat = coords[index]
            b_lon, b_lat = coords[index + 1]
            if haversine_m(a_lon, a_lat, b_lon, b_lat) > 1e-9:
                return initial_bearing_deg(a_lon, a_lat, b_lon, b_lat)
        raise RoutingError("corridor geometry has no usable segment")
    return initial_bearing_deg(lon1, lat1, lon2, lat2)


def derive_point_bearings(
    points: list[dict[str, Any]],
    corridor_coords: list[tuple[float, float]],
    cumulative: list[float],
) -> dict[str, float]:
    """Return the legal start bearing for each demand point.

    The corridor geometry is oriented from km_min to km_max. F points travel
    in increasing-km order and R points in decreasing-km order.
    """
    bearings: dict[str, float] = {}
    for point in points:
        tangent = _corridor_tangent_bearing(
            point["lon"], point["lat"], corridor_coords, cumulative
        )
        if point["dir"] == "F":
            bearings[point["id"]] = tangent
        elif point["dir"] == "R":
            bearings[point["id"]] = (tangent + 180.0) % 360.0
        else:
            raise RoutingError(f"invalid demand direction: {point['dir']!r}")
    return bearings


def _route_ints(duration: float, distance: float, label: str) -> tuple[int, int]:
    try:
        seconds = round_half_away(duration)
        metres = round_half_away(distance)
    except DataError as exc:
        raise RoutingError(f"invalid route values for {label}: {exc}") from exc
    return seconds, metres


def _make_run_id(moment: datetime, conn: sqlite3.Connection) -> str:
    stamp = moment.astimezone().strftime("%Y-%m-%dT%H-%MZ")
    for _ in range(20):
        candidate = f"{stamp}-{secrets.token_hex(2)}"
        exists = conn.execute(
            "SELECT 1 FROM run WHERE id = ?", (candidate,)
        ).fetchone()
        if exists is None:
            return candidate
    raise RoutingError("could not allocate a unique routing run id")


def run_routing(
    conn: sqlite3.Connection | str | None,
    corridor_id: str,
    *,
    run_id: str | None = None,
    client: OSRMTableClient | None = None,
    osrm_url: str | None = None,
    timeout: float = 10.0,
    max_retries: int = 2,
    retry_backoff_s: float = 0.5,
    max_locations: int = 100,
    max_snap_distance_m: float | None = 5000.0,
    bearing_range: int = 90,
    rules_path: str | None = None,
    speeds_path: str | None = None,
    rules_version: str | None = None,
    osm_date: str | None = None,
    engine: str = "osrm",
    engine_version: str | None = None,
    stabilise_min: int | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compute and persist a complete direction-aware routing matrix run.

    Unreachable (``null``) pairs are omitted from the tables and reported in
    the returned summary and run notes; they are never stored as zero seconds.
    Any request/response failure aborts before the run row is written.

    ``run.notes`` also records safe observability fields: duration, request
    batch/cell counts, validation failures, engine/engine version, dataset
    date and non-fatal warnings.  No coordinates, raw URLs or secrets are
    stored.  ``engine_version`` defaults to the ``OSRM_VERSION`` environment
    variable or ``"unspecified"`` (it is never inferred or fabricated).
    """
    started_perf = time.perf_counter()
    if not isinstance(corridor_id, str) or not corridor_id:
        raise RoutingValidationError("corridor_id must be a non-empty string")
    if not isinstance(engine, str) or not engine.strip():
        raise RoutingValidationError("engine must be a non-empty string")
    if engine_version is not None:
        if not isinstance(engine_version, str) or not engine_version.strip():
            raise RoutingValidationError("engine_version must be a non-empty string")
        effective_engine_version = engine_version.strip()
    else:
        effective_engine_version = (
            os.getenv("OSRM_VERSION", "").strip() or "unspecified"
        )
    if stabilise_min is not None and (
        isinstance(stabilise_min, bool) or stabilise_min not in (30, 120)
    ):
        raise RoutingValidationError("stabilise_min must be 30 or 120")

    with connection_scope(conn, require_exists=True) as con:
        corridor = load_corridor(con, corridor_id)
        points = load_demand_points(con, corridor_id)
        try:
            validate_demand_points(points, corridor)
        except DataError as exc:
            raise RoutingError(str(exc)) from exc
        rules = load_rules(con, rules_version, config_path=rules_path)
        thresholds = rules.get("thresholds")
        if not isinstance(thresholds, dict):
            raise RoutingError("rules.thresholds must be an object")
        off_corridor = require_non_negative_number(
            thresholds.get("off_corridor_m", 1000), "rules.thresholds.off_corridor_m"
        )
        geometry_coords = normalise_geojson_linestring(corridor["geojson_text"])
        try:
            oriented_coords, cumulative, _ = prepare_corridor_geometry(
                geometry_coords, points, max_point_distance_m=off_corridor
            )
        except DataError as exc:
            raise RoutingError(str(exc)) from exc
        hospitals = load_hospitals(con, gated=True)
        if not hospitals:
            raise RoutingError("no checked hospitals with designations to route")
        point_bearings = derive_point_bearings(points, oriented_coords, cumulative)

        speeds = load_speeds_config(speeds_path)
        effective_rules_version = str(rules.get("version", rules_version or ""))
        if rules_version is not None and effective_rules_version != str(rules_version):
            raise RoutingValidationError(
                "loaded rule set version does not match requested version"
            )
        if stabilise_min is None:
            stabilise_min = speeds["stabilise_scenarios_min"][0]
        if osm_date is None:
            osm_date = date.today().isoformat()
        try:
            date.fromisoformat(str(osm_date))
        except ValueError as exc:
            raise RoutingValidationError(f"invalid osm_date: {osm_date!r}") from exc

        if client is None:
            client = OSRMTableClient(
                osrm_url or os.getenv("OSRM_URL", DEFAULT_OSRM_URL),
                timeout=timeout,
                max_retries=max_retries,
                retry_backoff_s=retry_backoff_s,
                max_locations=max_locations,
                max_snap_distance_m=max_snap_distance_m,
                bearing_range=bearing_range,
            )

        hospital_coords = [
            {"lon": hospital["lon"], "lat": hospital["lat"]} for hospital in hospitals
        ]
        point_coords = [{"lon": point["lon"], "lat": point["lat"]} for point in points]
        reset_stats = getattr(client, "reset_stats", None)
        if callable(reset_stats):
            reset_stats()
        try:
            point_matrix = client.matrix(
                point_coords,
                hospital_coords,
                bearings=[point_bearings[point["id"]] for point in points],
            )
            hospital_matrix = client.matrix(hospital_coords, hospital_coords)
        except RoutingError:
            raise
        except Exception as exc:
            raise RoutingError(f"routing matrix failed: {exc}") from exc
        stats_getter = getattr(client, "stats", None)
        raw_stats = stats_getter() if callable(stats_getter) else None
        request_stats = (
            {
                str(key): int(value)
                for key, value in raw_stats.items()
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            }
            if isinstance(raw_stats, dict)
            else None
        )

        travel_rows: list[tuple[str, str, int, int]] = []
        unreachable_travel: list[str] = []
        for row_index, point in enumerate(points):
            row = point_matrix[row_index]
            if len(row) != len(hospitals):
                raise RoutingError("point-to-hospital matrix dimensions are invalid")
            for col_index, hospital in enumerate(hospitals):
                cell = row[col_index]
                label = f"{point['id']}->{hospital['id']}"
                if cell is None:
                    unreachable_travel.append(label)
                    continue
                seconds, metres = _route_ints(cell[0], cell[1], label)
                travel_rows.append((point["id"], hospital["id"], seconds, metres))

        hospital_travel_rows: list[tuple[str, str, int, int]] = []
        unreachable_h2h: list[str] = []
        for from_index, from_hospital in enumerate(hospitals):
            row = hospital_matrix[from_index]
            if len(row) != len(hospitals):
                raise RoutingError("hospital-to-hospital matrix dimensions are invalid")
            for to_index, to_hospital in enumerate(hospitals):
                if from_index == to_index:
                    continue
                cell = row[to_index]
                label = f"{from_hospital['id']}->{to_hospital['id']}"
                if cell is None:
                    unreachable_h2h.append(label)
                    continue
                seconds, metres = _route_ints(cell[0], cell[1], label)
                hospital_travel_rows.append(
                    (from_hospital["id"], to_hospital["id"], seconds, metres)
                )

        moment = now or utc_now()
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=utc_now().tzinfo)
        started_at = iso_utc(moment)
        if run_id is None:
            allocated_run_id = _make_run_id(moment, con)
        else:
            if not isinstance(run_id, str) or not run_id.strip():
                raise RoutingValidationError("run_id must be a non-empty string")
            existing = con.execute(
                "SELECT 1 FROM run WHERE id = ?", (run_id,)
            ).fetchone()
            if existing is not None:
                raise RoutingError(f"run id already exists: {run_id}")
            allocated_run_id = run_id

        warnings: list[str] = []
        if unreachable_travel:
            warnings.append(
                f"{len(unreachable_travel)} travel pair(s) unreachable and omitted from tables"
            )
        if unreachable_h2h:
            warnings.append(
                f"{len(unreachable_h2h)} hospital-to-hospital pair(s) unreachable and omitted from tables"
            )
        duration_ms = round((time.perf_counter() - started_perf) * 1000.0, 3)
        notes = {
            "complete": True,
            "demand_points": len(points),
            "hospitals": len(hospitals),
            "travel_pairs": len(points) * len(hospitals),
            "travel_stored": len(travel_rows),
            "hospital_travel_pairs": len(hospitals) * (len(hospitals) - 1),
            "hospital_travel_stored": len(hospital_travel_rows),
            "unreachable_travel_count": len(unreachable_travel),
            "unreachable_hospital_travel_count": len(unreachable_h2h),
            "unreachable_travel": unreachable_travel,
            "unreachable_hospital_travel": unreachable_h2h,
            "bearing_constraints_applied": True,
            "engine": engine,
            "engine_version": effective_engine_version,
            "profile": OSRM_PROFILE,
            "osm_date": osm_date,
            "duration_ms": duration_ms,
            "validation_failures": 0,
            "request_stats": request_stats,
            "warnings": warnings,
        }
        try:
            with con:
                con.execute(
                    "INSERT INTO run (id, corridor_id, started_at, osm_date, engine, "
                    "speed_day, speed_night, stabilise_min, rules_version, notes) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        allocated_run_id,
                        corridor_id,
                        started_at,
                        osm_date,
                        engine,
                        speeds["day"],
                        speeds["night"],
                        stabilise_min,
                        effective_rules_version,
                        json.dumps(notes, sort_keys=True, separators=(",", ":")),
                    ),
                )
                if travel_rows:
                    con.executemany(
                        "INSERT INTO travel (from_id, hospital_id, seconds, metres, run_id) "
                        "VALUES (?, ?, ?, ?, ?)",
                        [(*row, allocated_run_id) for row in travel_rows],
                    )
                if hospital_travel_rows:
                    con.executemany(
                        "INSERT INTO hospital_travel "
                        "(from_hospital, to_hospital, seconds, metres, run_id) "
                        "VALUES (?, ?, ?, ?, ?)",
                        [(*row, allocated_run_id) for row in hospital_travel_rows],
                    )
        except sqlite3.IntegrityError as exc:
            raise RoutingError(f"cannot store routing run: {exc}") from exc

        return {
            "run_id": allocated_run_id,
            "corridor_id": corridor_id,
            "started_at": started_at,
            "osm_date": osm_date,
            "engine": engine,
            "engine_version": effective_engine_version,
            "rules_version": effective_rules_version,
            "speed_day": speeds["day"],
            "speed_night": speeds["night"],
            "stabilise_min": stabilise_min,
            "demand_points": len(points),
            "hospitals": len(hospitals),
            "travel_rows": len(travel_rows),
            "hospital_travel_rows": len(hospital_travel_rows),
            "unreachable_travel": unreachable_travel,
            "unreachable_hospital_travel": unreachable_h2h,
            "duration_ms": duration_ms,
            "validation_failures": 0,
            "request_stats": request_stats,
            "warnings": warnings,
        }


def main(argv: list[str] | None = None) -> int:
    from .cli import main as cli_main

    return cli_main(["route", *(argv or [])])


if __name__ == "__main__":  # pragma: no cover - module entry point
    raise SystemExit(main())
