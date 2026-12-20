"""General hospital directory near a location, independent of clinical eligibility. Owner: M2.

Rules (contract: contracts/v2/openapi.yaml postDirectoryNearby):
- The directory lists hospitals in the active release within a radius. It never filters on capabilities, so an
  empty capability set cannot produce an empty directory.
- Designations (NK-48 level, CMCHIS empanelment) are listings in official sources. They are labelled as
  designations. They are not verified equipment and not current availability.
- verified_equipment is "not_documented" unless a documented hospital-capability evidence link exists in the release.
  Absence of evidence is never shown as absence.
- current_availability is always "not_available_in_source".
- Road ETA comes only from the OSRM routing client. When routing is not configured or fails, the ETA is
  unavailable with a reason. Straight-line distance is used only to choose the candidate pool and to order
  records whose road ETA is unavailable. It is never returned as an ETA or a distance.
- clinically_eligible_candidates is always null here: the release holds no capability evidence for any
  requirement, so no clinical candidate list is produced by this endpoint.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

import httpx
from pydantic import Field

from api.v2.database import read_unit
from api.v2.models import Coordinates, DatasetVersion, WireModel
from api.v2.repository import _search_box
from core_v2.errors import DatasetVersionMismatch, InvalidRequest, RoutingUnavailable
from core_v2.geo import haversine_m

DIRECTORY_SCOPE = "general_directory_independent_of_clinical_eligibility"
DEFAULT_RADIUS_M = 25_000.0
MAX_RADIUS_M = 100_000.0
DEFAULT_LIMIT = 20
MAX_LIMIT = 50
# Road ETA is requested for this many nearest hospitals (by straight line). Bounds OSRM calls per request.
ETA_CANDIDATE_POOL = 50
# After this many consecutive routing failures the remaining candidates are not sent to OSRM.
ROUTING_FAILURE_LIMIT = 3

EQUIPMENT_NOT_DOCUMENTED = "not_documented"
AVAILABILITY_NOT_IN_SOURCE = "not_available_in_source"
NO_CAPABILITY_REASON = "no_capability_evidence_for_requirement"

LABELS = {
    "designation": (
        "Designations are listings in official sources (NK-48 level, CMCHIS empanelment). "
        "They are not verified equipment and not current availability."
    ),
    "verified_equipment": (
        "not_documented means no documented equipment evidence exists in the release. It does not mean absent."
    ),
    "current_availability": "The release holds no current availability data. Availability is not_available_in_source.",
    "road_eta": "Road ETA is from OSRM only. unavailable means no road ETA could be computed. It is not a straight-line value.",
}


class DirectoryNearbyRequest(WireModel):
    origin: Coordinates
    radius_m: float = Field(default=DEFAULT_RADIUS_M, gt=0, le=MAX_RADIUS_M)
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)
    dataset_version: DatasetVersion | None = None


def _placeholders(n: int) -> str:
    return ",".join("?" for _ in range(n))


def _check_inputs(lat: float, lon: float, radius_m: float, limit: int) -> None:
    if not (math.isfinite(lat) and math.isfinite(lon)) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise InvalidRequest("origin is outside WGS84 range")
    if not (math.isfinite(radius_m) and 0 < radius_m <= MAX_RADIUS_M):
        raise InvalidRequest(f"radius_m must be in (0, {MAX_RADIUS_M:.0f}]")
    if not (isinstance(limit, int) and 1 <= limit <= MAX_LIMIT):
        raise InvalidRequest(f"limit must be an integer in [1, {MAX_LIMIT}]")


def _spatial_pool(conn: Any, lat: float, lon: float, radius_m: float) -> list[dict[str, Any]]:
    """Hospitals with coordinates within radius_m, nearest first (straight line, ordering key only)."""
    min_lat, max_lat, min_lon, max_lon = _search_box(lat, lon, radius_m)
    rows = conn.execute(
        """
        SELECT h.hospital_id, h.name_en, h.name_ta, h.district, h.lat, h.lon, h.coordinates_verified,
               h.coordinate_source, h.ownership, h.facility_type
        FROM v2_hospital_spatial AS s
        JOIN v2_hospital_spatial_key AS k ON k.spatial_id = s.spatial_id
        JOIN v2_hospital AS h ON h.hospital_id = k.hospital_id
        WHERE s.min_lat <= ? AND s.max_lat >= ? AND s.min_lon <= ? AND s.max_lon >= ?
          AND h.lat IS NOT NULL AND h.lon IS NOT NULL
          AND h.identity_match_status = 'resolved'
        """,
        (max_lat, min_lat, max_lon, min_lon),
    ).fetchall()
    ranked: list[tuple[float, str, dict[str, Any]]] = []
    for row in rows:
        distance = haversine_m(lat, lon, row["lat"], row["lon"])
        if distance <= radius_m:
            ranked.append((distance, row["hospital_id"], dict(row)))
    ranked.sort(key=lambda item: (item[0], item[1]))
    return [dict(row, _straight_line_m=distance) for distance, _, row in ranked]


def _designations_by_hospital(conn: Any, hospital_ids: Iterable[str]) -> dict[str, list[dict[str, Any]]]:
    ids = list(hospital_ids)
    if not ids:
        return {}
    rows = conn.execute(
        f"""
        SELECT d.designation_id, d.hospital_id, d.scheme, d.level, d.status, d.source_year, d.edc_date_raw,
               e.source_id, e.source_record_id, e.source_row_number, e.source_data_date AS evidence_source_date,
               e.retrieved_at AS evidence_retrieved_at, e.verification,
               s.source_name, s.source_url, s.source_data_date AS source_date, s.retrieved_at AS source_retrieved_at
        FROM v2_designation AS d
        LEFT JOIN v2_evidence_link AS l
               ON l.subject_type = 'designation' AND l.subject_id = CAST(d.designation_id AS TEXT)
        LEFT JOIN v2_evidence AS e ON e.evidence_id = l.evidence_id
        LEFT JOIN v2_source AS s ON s.source_id = e.source_id
        WHERE d.hospital_id IN ({_placeholders(len(ids))})
        ORDER BY d.hospital_id, d.designation_id
        """,
        ids,
    ).fetchall()
    grouped: dict[int, dict[str, Any]] = {}
    by_hospital: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        did = row["designation_id"]
        if did not in grouped:
            level = row["level"]
            status = row["status"]
            label = f"{row['scheme']} level {level}" if level is not None else row["scheme"]
            label += " (listed in source)" if status == "listed" else f" ({status} in source)"
            grouped[did] = {
                "designation_id": did,
                "scheme": row["scheme"],
                "level": level,
                "status": status,
                "label": label,
                "source_year": row["source_year"],
                "edc_date_raw": row["edc_date_raw"],
                "source_ids": [],
                "sources": [],
            }
            by_hospital.setdefault(row["hospital_id"], []).append(grouped[did])
        if row["source_id"] is not None:
            entry = grouped[did]
            if row["source_id"] not in entry["source_ids"]:
                entry["source_ids"].append(row["source_id"])
            entry["sources"].append(
                {
                    "source_id": row["source_id"],
                    "source_name": row["source_name"],
                    "source_url": row["source_url"],
                    "source_record_id": row["source_record_id"],
                    "source_row_number": row["source_row_number"],
                    "source_data_date": row["source_date"] or row["evidence_source_date"],
                    "retrieved_at": row["source_retrieved_at"] or row["evidence_retrieved_at"],
                    "verification": row["verification"],
                }
            )
    return by_hospital


def _documented_equipment(conn: Any, hospital_ids: Iterable[str]) -> dict[str, list[str]]:
    """Capability codes with a documented or human-verified evidence link. Empty when the release has none."""
    ids = list(hospital_ids)
    if not ids:
        return {}
    caps = conn.execute(
        f"""
        SELECT hospital_id, capability_code FROM v2_hospital_capability
        WHERE status = 'documented' AND hospital_id IN ({_placeholders(len(ids))})
        """,
        ids,
    ).fetchall()
    if not caps:
        return {}
    keys = {f"{r['hospital_id']}|{r['capability_code']}": (r["hospital_id"], r["capability_code"]) for r in caps}
    key_list = list(keys)
    linked = conn.execute(
        f"""
        SELECT DISTINCT subject_id FROM v2_evidence_link
        WHERE subject_type = 'hospital_capability' AND status IN ('documented', 'human_verified')
          AND subject_id IN ({_placeholders(len(key_list))})
        """,
        key_list,
    ).fetchall()
    result: dict[str, list[str]] = {}
    for row in linked:
        hospital_id, code = keys[row["subject_id"]]
        result.setdefault(hospital_id, []).append(code)
    return {h: sorted(codes) for h, codes in result.items()}


def _release_version(conn: Any, requested: str | None) -> str:
    row = conn.execute("SELECT dataset_version FROM v2_dataset_release").fetchone()
    if row is None:
        raise InvalidRequest("release database holds no active release")
    active = row["dataset_version"]
    if requested is not None and requested != active:
        raise DatasetVersionMismatch(
            f"requested dataset_version {requested} is not the active version {active}",
            details={"active_dataset_version": active},
        )
    return active


def _road_eta(routing: Any, origin: Mapping[str, float], hospital: Mapping[str, Any]) -> dict[str, Any]:
    destination = {
        "hospital_id": hospital["hospital_id"],
        "coordinates": {"lat": hospital["lat"], "lon": hospital["lon"]},
    }
    try:
        estimate = routing.estimate(dict(origin), destination)
    except (RoutingUnavailable, httpx.HTTPError):
        return {"status": "unavailable", "reason": "routing_unavailable"}
    if estimate.get("engine") != "osrm":
        return {"status": "unavailable", "reason": "non_road_engine_rejected"}
    return {
        "status": "available",
        "duration_s": estimate["duration_s"],
        "distance_m": estimate["distance_m"],
        "engine": "osrm",
        "calculated_at": estimate["calculated_at"],
    }


def _road_etas(routing: Any, origin: Mapping[str, float], pool: list[dict[str, Any]]) -> tuple[dict[str, dict], str]:
    """Road ETA per hospital id. Returns (etas, routing_state). A circuit breaker stops calls after repeated failures."""
    if routing is None or not hasattr(routing, "estimate"):
        return {h["hospital_id"]: {"status": "unavailable", "reason": "routing_not_configured"} for h in pool}, \
            "not_configured"
    etas: dict[str, dict] = {}
    consecutive_failures = 0
    successes = 0
    for hospital in pool:
        if consecutive_failures >= ROUTING_FAILURE_LIMIT:
            etas[hospital["hospital_id"]] = {"status": "unavailable", "reason": "routing_unavailable_skipped"}
            continue
        eta = _road_eta(routing, origin, hospital)
        etas[hospital["hospital_id"]] = eta
        if eta["status"] == "available":
            successes += 1
            consecutive_failures = 0
        else:
            consecutive_failures += 1
    if successes:
        return etas, "available"
    return etas, "unavailable"


def _record(hospital: Mapping[str, Any], eta: dict[str, Any], designations: list[dict[str, Any]],
            equipment: list[str] | None) -> dict[str, Any]:
    return {
        "hospital_id": hospital["hospital_id"],
        "name": hospital["name_en"],
        "name_ta": hospital["name_ta"],
        "district": hospital["district"],
        "facility_type": hospital["facility_type"],
        "ownership": hospital["ownership"],
        "coordinates": {"lat": hospital["lat"], "lon": hospital["lon"]},
        "coordinates_verified": bool(hospital["coordinates_verified"]),
        "coordinate_source": hospital["coordinate_source"],
        "road_eta": eta,
        "designations": designations,
        "verified_equipment": "documented" if equipment else EQUIPMENT_NOT_DOCUMENTED,
        "verified_equipment_items": equipment or [],
        "current_availability": AVAILABILITY_NOT_IN_SOURCE,
    }


def nearby_directory(
    db_path: Any,
    origin: Mapping[str, float],
    *,
    routing: Any,
    radius_m: float = DEFAULT_RADIUS_M,
    limit: int = DEFAULT_LIMIT,
    dataset_version: str | None = None,
) -> dict[str, Any]:
    """Directory records within radius_m of origin, independent of capabilities. See module docstring."""
    lat = float(origin["lat"])
    lon = float(origin["lon"])
    _check_inputs(lat, lon, radius_m, limit)

    with read_unit(db_path) as conn:
        active = _release_version(conn, dataset_version)
        within = _spatial_pool(conn, lat, lon, radius_m)
        pool = within[:ETA_CANDIDATE_POOL]
        ids = [h["hospital_id"] for h in pool]
        designations = _designations_by_hospital(conn, ids)
        equipment = _documented_equipment(conn, ids)

    etas, routing_state = _road_etas(routing, {"lat": lat, "lon": lon}, pool)
    with_eta = [h for h in pool if etas[h["hospital_id"]]["status"] == "available"]
    without_eta = [h for h in pool if etas[h["hospital_id"]]["status"] != "available"]
    with_eta.sort(key=lambda h: (etas[h["hospital_id"]]["duration_s"], h["_straight_line_m"], h["hospital_id"]))
    ordered = with_eta + without_eta
    selected = ordered[:limit]

    records = [
        _record(h, etas[h["hospital_id"]], designations.get(h["hospital_id"], []), equipment.get(h["hospital_id"]))
        for h in selected
    ]
    warnings: list[str] = []
    if len(within) > len(pool):
        warnings.append(
            f"Road ETA ranking covers the nearest {len(pool)} of {len(within)} hospitals within radius. "
            "Other hospitals in radius are not listed."
        )
    if routing_state != "available":
        warnings.append(
            "Road ETA is unavailable for all listed records. Records are ordered by straight-line position only, "
            "which is not an ETA."
        )
    return {
        "directory": records,
        "directory_scope": DIRECTORY_SCOPE,
        "origin": {"lat": lat, "lon": lon},
        "radius_m": radius_m,
        "within_radius_count": len(within),
        "returned_count": len(records),
        "ordering": "road_eta_then_straight_line_position" if routing_state == "available"
        else "straight_line_position_only",
        "road_routing": {"engine": "osrm", "state": routing_state, "candidates_checked": len(pool)},
        "dataset_version": active,
        "clinically_eligible_candidates": None,
        "clinically_eligible_reason": NO_CAPABILITY_REASON,
        "labels": LABELS,
        "warnings": warnings,
    }
