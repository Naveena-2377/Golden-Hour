"""SQLite implementation of core_v2.interfaces.HospitalRepository. Owner: M2.

Reads one active release database (see db/v2/schema.sql and api/v2/importer.py). Every public call
opens its own read-only snapshot, so a call never mixes two releases.

Projection rules from the dataset release (contracts/v2/dataset.schema.json) to the wire hospital
(contracts/v2/domain.schema.json, hospital):
- ownership 'unknown' is projected as 'other' (the wire enum has no 'unknown').
- A schedule with always_open NULL and no intervals is projected as null. With intervals, always_open
  is false (the wire requires a boolean).
- availability is always [] (static release, no live availability).
- Contacts, scheme specialties, alternate names and external ids are not on the wire.
- Evidence records take source_name and source_url from v2_source. published_at is null, because the
  release carries no publication date. Only the source data date is kept.

Spatial search:
- Hospitals with null coordinates are never returned by search(). They stay available by get().
- Hospitals whose identity_match_status is review_required are not returned by search(). Unresolved
  identity matches are never published as referral candidates. They stay available by get().
- The R*Tree gives a bounding-box prefilter. Exact distance uses core_v2.geo.haversine_m. Results are
  sorted by (distance, hospital_id).
"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from api.v2.database import DatabaseNotReady, read_unit
from core_v2.errors import DatasetVersionMismatch, HospitalNotFound, InvalidRequest
from core_v2.geo import EARTH_RADIUS_M, haversine_m

Wire = dict[str, Any]

DEFAULT_SEARCH_DISTANCE_M = 50_000.0  # same default as core_v2.mocks.services.MockHospitalRepository
MAX_SEARCH_DISTANCE_M = 500_000.0
MAX_SEARCH_LIMIT = 500
_IN_CHUNK = 500  # keeps IN (...) lists well under SQLite's host parameter limit
_SEARCH_INFLATE = 1.001  # bounding-box margin so float32 R*Tree coordinates never drop a true match


def _coords(lat: float | None, lon: float | None) -> Wire | None:
    if lat is None or lon is None:
        return None
    return {"lat": lat, "lon": lon}


def _wire_ownership(value: str) -> str:
    return "other" if value == "unknown" else value


def capability_key(hospital_id: str, capability_code: str) -> str:
    """Subject id for a hospital capability in v2_evidence_link and v2_schedule.owner_key."""
    return f"{hospital_id}|{capability_code}"


def _active_release(conn: sqlite3.Connection) -> sqlite3.Row:
    try:
        rows = conn.execute("SELECT * FROM v2_dataset_release").fetchall()
    except sqlite3.OperationalError as exc:
        raise DatabaseNotReady(f"not a v2 release database: {exc}") from exc
    if len(rows) != 1:
        raise DatabaseNotReady(f"expected one active release, found {len(rows)}")
    return rows[0]


def _check_version(active: str, requested: str | None) -> None:
    if requested is not None and requested != active:
        raise DatasetVersionMismatch(f"release {requested} is not active", details={"active": active})


def _evidence_ids(conn: sqlite3.Connection, subject_type: str, subject_id: str, field_path: str = "") -> list[str]:
    rows = conn.execute(
        "SELECT evidence_id FROM v2_evidence_link "
        "WHERE subject_type = ? AND subject_id = ? AND field_path = ? ORDER BY evidence_id",
        (subject_type, subject_id, field_path),
    ).fetchall()
    return [row["evidence_id"] for row in rows]


def _schedule_wire(conn: sqlite3.Connection, schedule_id: int | None) -> Wire | None:
    if schedule_id is None:
        return None
    owner = conn.execute(
        "SELECT owner_key, always_open FROM v2_schedule WHERE schedule_id = ?", (schedule_id,)
    ).fetchone()
    intervals = conn.execute(
        "SELECT weekday, opens_at, closes_at FROM v2_schedule_interval "
        "WHERE schedule_id = ? ORDER BY weekday, opens_at, closes_at",
        (schedule_id,),
    ).fetchall()
    if owner["always_open"] is None:
        if not intervals:
            return None
        always_open = False
    else:
        always_open = bool(owner["always_open"])
    return {
        "timezone": "Asia/Kolkata",
        "always_open": always_open,
        "weekly_hours": [
            {"weekday": r["weekday"], "opens_at": r["opens_at"], "closes_at": r["closes_at"]}
            for r in intervals
        ],
        "evidence_ids": _evidence_ids(conn, "schedule", owner["owner_key"]),
    }


def _capabilities_wire(conn: sqlite3.Connection, hospital_id: str) -> list[Wire]:
    rows = conn.execute(
        "SELECT capability_code, status, quantity, schedule_id FROM v2_hospital_capability "
        "WHERE hospital_id = ? ORDER BY capability_code",
        (hospital_id,),
    ).fetchall()
    return [
        {
            "capability_code": r["capability_code"],
            "status": r["status"],
            "quantity": r["quantity"],
            "schedule": _schedule_wire(conn, r["schedule_id"]),
            "evidence_ids": _evidence_ids(conn, "hospital_capability", capability_key(hospital_id, r["capability_code"])),
        }
        for r in rows
    ]


def _designations_wire(conn: sqlite3.Connection, hospital_id: str) -> list[Wire]:
    rows = conn.execute(
        "SELECT designation_id, scheme, level FROM v2_designation WHERE hospital_id = ? ORDER BY designation_id",
        (hospital_id,),
    ).fetchall()
    return [
        {
            "scheme": r["scheme"],
            "level": r["level"],
            "evidence_ids": _evidence_ids(conn, "designation", str(r["designation_id"])),
        }
        for r in rows
    ]


def _hospital_wire(conn: sqlite3.Connection, row: sqlite3.Row) -> Wire:
    hospital_id = row["hospital_id"]
    return {
        "hospital_id": hospital_id,
        "name": {"en": row["name_en"], "ta": row["name_ta"]},
        "district": row["district"],
        "address": row["address"],
        "coordinates": _coords(row["lat"], row["lon"]),
        "entrance_coordinates": _coords(row["entrance_lat"], row["entrance_lon"]),
        "coordinates_verified": bool(row["coordinates_verified"]),
        "ownership": _wire_ownership(row["ownership"]),
        "emergency_phone": row["emergency_phone"],
        "phone_verified": bool(row["phone_verified"]),
        "capabilities": _capabilities_wire(conn, hospital_id),
        "availability": [],
        "designations": _designations_wire(conn, hospital_id),
        "evidence_ids": _evidence_ids(conn, "hospital", hospital_id),
    }


def _search_box(lat: float, lon: float, radius_m: float) -> tuple[float, float, float, float]:
    """Return (min_lat, max_lat, min_lon, max_lon) that contains every point within radius_m."""
    angular = radius_m / EARTH_RADIUS_M
    dlat = math.degrees(angular) * _SEARCH_INFLATE + 1e-9
    min_lat, max_lat = max(-90.0, lat - dlat), min(90.0, lat + dlat)
    cos_lat = math.cos(math.radians(lat))
    if max_lat >= 90.0 or min_lat <= -90.0 or cos_lat <= math.sin(angular):
        return min_lat, max_lat, -180.0, 180.0  # circle reaches a pole: no longitude bound
    dlon = math.degrees(math.asin(math.sin(angular) / cos_lat)) * _SEARCH_INFLATE + 1e-9
    min_lon, max_lon = lon - dlon, lon + dlon
    if min_lon < -180.0 or max_lon > 180.0:
        return min_lat, max_lat, -180.0, 180.0  # antimeridian: fall back to a full longitude range
    return min_lat, max_lat, min_lon, max_lon


def _number(value: Any, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise InvalidRequest(f"{name} must be a number") from exc
    if math.isnan(number) or math.isinf(number):
        raise InvalidRequest(f"{name} must be finite")
    return number


class SqliteHospitalRepository:
    """Implements core_v2.interfaces.HospitalRepository over one release database file."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)

    def active_dataset_version(self) -> str:
        with read_unit(self.db_path) as conn:
            return _active_release(conn)["dataset_version"]

    def get(self, hospital_id: str, dataset_version: str | None = None) -> Wire:
        with read_unit(self.db_path) as conn:
            _check_version(_active_release(conn)["dataset_version"], dataset_version)
            row = conn.execute("SELECT * FROM v2_hospital WHERE hospital_id = ?", (hospital_id,)).fetchone()
            if row is None:
                raise HospitalNotFound(f"unknown hospital {hospital_id}")
            return _hospital_wire(conn, row)

    def search(self, origin: Mapping[str, float], constraints: Mapping[str, Any]) -> list[Wire]:
        lat = _number(origin.get("lat"), "origin.lat")
        lon = _number(origin.get("lon"), "origin.lon")
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            raise InvalidRequest("origin is outside WGS84 range")
        radius = _number(constraints.get("max_distance_m", DEFAULT_SEARCH_DISTANCE_M), "max_distance_m")
        if not 0.0 < radius <= MAX_SEARCH_DISTANCE_M:
            raise InvalidRequest(f"max_distance_m must be in (0, {MAX_SEARCH_DISTANCE_M:.0f}]")
        limit = constraints.get("limit")
        if limit is not None and not (isinstance(limit, int) and 1 <= limit <= MAX_SEARCH_LIMIT):
            raise InvalidRequest(f"limit must be an integer in [1, {MAX_SEARCH_LIMIT}]")
        min_lat, max_lat, min_lon, max_lon = _search_box(lat, lon, radius)

        with read_unit(self.db_path) as conn:
            _check_version(_active_release(conn)["dataset_version"], constraints.get("dataset_version"))
            candidates = conn.execute(
                """
                SELECT h.hospital_id, h.lat, h.lon
                FROM v2_hospital_spatial AS s
                JOIN v2_hospital_spatial_key AS k ON k.spatial_id = s.spatial_id
                JOIN v2_hospital AS h ON h.hospital_id = k.hospital_id
                WHERE s.min_lat <= ? AND s.max_lat >= ? AND s.min_lon <= ? AND s.max_lon >= ?
                  AND h.lat IS NOT NULL AND h.lon IS NOT NULL
                  AND h.identity_match_status = 'resolved'
                """,
                (max_lat, min_lat, max_lon, min_lon),
            ).fetchall()
            ranked: list[tuple[float, str]] = []
            for row in candidates:
                distance = haversine_m(lat, lon, row["lat"], row["lon"])
                if distance <= radius:
                    ranked.append((distance, row["hospital_id"]))
            ranked.sort()
            if limit is not None:
                ranked = ranked[:limit]
            results: list[Wire] = []
            for _, hospital_id in ranked:
                row = conn.execute("SELECT * FROM v2_hospital WHERE hospital_id = ?", (hospital_id,)).fetchone()
                results.append(_hospital_wire(conn, row))
            return results

    def get_evidence(self, evidence_ids: Sequence[str]) -> list[Wire]:
        wanted = list(dict.fromkeys(evidence_ids))
        if not wanted:
            return []
        found: dict[str, Wire] = {}
        with read_unit(self.db_path) as conn:
            _active_release(conn)
            for start in range(0, len(wanted), _IN_CHUNK):
                chunk = wanted[start:start + _IN_CHUNK]
                placeholders = ",".join("?" * len(chunk))
                rows = conn.execute(
                    "SELECT e.evidence_id, s.source_name, s.source_url, "
                    "COALESCE(e.retrieved_at, s.retrieved_at) AS retrieved_at, "
                    "e.verified_at, e.verification "
                    "FROM v2_evidence AS e JOIN v2_source AS s ON s.source_id = e.source_id "
                    f"WHERE e.evidence_id IN ({placeholders})",
                    chunk,
                ).fetchall()
                for row in rows:
                    found[row["evidence_id"]] = {
                        "evidence_id": row["evidence_id"],
                        "source_name": row["source_name"],
                        "source_url": row["source_url"],
                        "retrieved_at": row["retrieved_at"],
                        "published_at": None,
                        "verified_at": row["verified_at"],
                        "verification": row["verification"],
                    }
        return [found[i] for i in wanted if i in found]

    def get_manifest(self) -> Wire:
        """Domain datasetManifest (domain.schema.json) projected from the active release row. No assets."""
        with read_unit(self.db_path) as conn:
            row = _active_release(conn)
        return {
            "version": row["dataset_version"],
            "schema_version": row["schema_version"],
            "generated_at": row["generated_at"],
            "source_cutoff": row["source_cutoff"],
            "hospital_count": row["hospital_count"],
            "district_count": row["district_count"],
            "synthetic": bool(row["synthetic"]),
            "demo": bool(row["demo"]),
            "assets": [],
        }
