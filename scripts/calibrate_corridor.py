"""Corridor geometry calibration investigation (M1 Phase 2).

Compares the Phase 1 provisional OSRM connector route with an OSRM car route
between NH-48 mainline endpoints, projects independent anchor coordinates onto
both geometries in UTM 44N, and writes:

- data/raw/derived/m1_corridor_calibration.json (audit evidence, derived)
- data/curated/corridor.geojson (calibrated draft geometry + metadata)

No official alignment or exact chainage is claimed. Raw source files are not
edited. Run from the repository root:

    python scripts/calibrate_corridor.py
"""

from __future__ import annotations

import hashlib
import itertools
import json
import math
from pathlib import Path
from typing import Any

from pyproj import Transformer

ROOT = Path(__file__).resolve().parents[1]
OLD_GEOJSON = ROOT / "data" / "raw" / "derived" / "corridor_provisional_phase1.geojson"
CALIBRATED_ROUTE = ROOT / "data" / "raw" / "derived" / "corridor_osrm_calibrated_raw.json"
OUT_EVIDENCE = ROOT / "data" / "raw" / "derived" / "m1_corridor_calibration.json"
OUT_GEOJSON = ROOT / "data" / "curated" / "corridor.geojson"

UTM = "EPSG:32644"
TO_UTM = Transformer.from_crs("EPSG:4326", UTM, always_xy=True)
TO_WGS84 = Transformer.from_crs(UTM, "EPSG:4326", always_xy=True)
OFFICIAL_START_KM = 13.8
OFFICIAL_END_KM = 107.091
OFFICIAL_SPAN_M = (OFFICIAL_END_KM - OFFICIAL_START_KM) * 1000.0

# Independent anchor locations (not used to draw the geometry). Chainage
# references are converted to km from the 13.800 km corridor start.
ANCHORS: list[dict[str, Any]] = [
    {
        "key": "nhai_pim_wayside_site",
        "name": "NHAI wayside amenity site, NH-48 Km 50+800 LHS",
        "lat": 12.921900,
        "lon": 79.874400,
        "official_relative_km": 37.0,
        "reference": "NHAI WSA PIM South Zone p.2/p.10: NH48/50+800/LHS/Kancheepuram; coordinates 12.921900, 79.874400",
    },
    {
        "key": "nemili_toll_plaza",
        "name": "Nemili/Sriperumbudur toll plaza (existing)",
        "lat": 12.9818087,
        "lon": 79.9692083,
        "official_relative_km": 24.0,
        "reference": "OSM node/256215709 'Nemili Toll Plaza'; FSR (Feb 2011) p.30/p.32 existing toll plaza at Km 37.800 (37.800-13.800=24.000)",
    },
    {
        "key": "walajapet_toll_plaza",
        "name": "Chennasamudram/Walajapet toll plaza (existing)",
        "lat": 12.9108435,
        "lon": 79.4010784,
        "official_relative_km": 91.1,
        "alternate_relative_km": 91.19,
        "reference": "OSM node/2288704055 'Walajapet Toll'; FSR p.30/p.32 existing toll plaza at Km 104.900 (104.900-13.800=91.100); EOI p.12/p.18 Annexure lists Km 104/990 (104.990-13.800=91.190)",
    },
    {
        "key": "fsr_walajapet_nh46_junction",
        "name": "FSR Walajapet end: bypass intersection with NH-46",
        "lat": 12.916794,
        "lon": 79.386562,
        "official_relative_km": 93.0,
        "reference": "OSM junction coordinate near NH-40/NH-46 Walajapet; FSR Executive Summary p.5/p.23/p.26 end Km 106.800 (106.800-13.800=93.000); FSR predates the RFP span 13.800-107.091",
    },
]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def utm_points(coords: list[list[float]]) -> list[tuple[float, float]]:
    return [TO_UTM.transform(float(lon), float(lat)) for lon, lat in coords]


def cumulative_lengths(points: list[tuple[float, float]]) -> list[float]:
    cumulative = [0.0]
    for first, second in itertools.pairwise(points):
        cumulative.append(
            cumulative[-1] + math.hypot(second[0] - first[0], second[1] - first[1])
        )
    return cumulative


def project(
    points: list[tuple[float, float]],
    cumulative: list[float],
    lat: float,
    lon: float,
) -> dict[str, float]:
    x, y = TO_UTM.transform(lon, lat)
    best: tuple[float, float] | None = None
    for index, (first, second) in enumerate(itertools.pairwise(points)):
        dx = second[0] - first[0]
        dy = second[1] - first[1]
        length_sq = dx * dx + dy * dy
        t = 0.0
        if length_sq > 0:
            t = max(0.0, min(1.0, ((x - first[0]) * dx + (y - first[1]) * dy) / length_sq))
        px = first[0] + t * dx
        py = first[1] + t * dy
        distance = math.hypot(x - px, y - py)
        s = cumulative[index] + t * math.sqrt(length_sq)
        if best is None or distance < best[0]:
            best = (distance, s)
    assert best is not None
    return {"off_geometry_m": round(best[0], 1), "along_geometry_m": round(best[1], 1)}


def haversine_length_m(coords: list[list[float]]) -> float:
    radius = 6371000.0
    total = 0.0
    for (lon1, lat1), (lon2, lat2) in itertools.pairwise(coords):
        p1, p2 = math.radians(lat1), math.radians(lat2)
        dphi = math.radians(lat2 - lat1)
        dlambda = math.radians(lon2 - lon1)
        a = (
            math.sin(dphi / 2) ** 2
            + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
        )
        total += 2 * radius * math.asin(math.sqrt(a))
    return total


def evaluate(coords: list[list[float]]) -> dict[str, Any]:
    points = utm_points(coords)
    cumulative = cumulative_lengths(points)
    total = cumulative[-1]
    anchors: dict[str, Any] = {}
    for anchor in ANCHORS:
        projected = project(points, cumulative, anchor["lat"], anchor["lon"])
        official_m = anchor["official_relative_km"] * 1000.0
        linear_m = total * (official_m / OFFICIAL_SPAN_M)
        entry: dict[str, Any] = {
            "name": anchor["name"],
            "lat": anchor["lat"],
            "lon": anchor["lon"],
            "official_relative_km": anchor["official_relative_km"],
            "official_relative_m": official_m,
            "reference": anchor["reference"],
            **projected,
            "residual_m": round(projected["along_geometry_m"] - official_m, 1),
            "linear_map_position_m": round(linear_m, 1),
            "linear_map_error_vs_anchor_m": round(linear_m - projected["along_geometry_m"], 1),
        }
        if "alternate_relative_km" in anchor:
            alternate_m = anchor["alternate_relative_km"] * 1000.0
            entry["alternate_relative_km"] = anchor["alternate_relative_km"]
            entry["residual_vs_alternate_m"] = round(
                projected["along_geometry_m"] - alternate_m, 1
            )
        anchors[anchor["key"]] = entry
    end = project(points, cumulative, coords[-1][1], coords[-1][0])
    anchors["endpoint_rfp_end"] = {
        "name": "End of geometry vs NHAI RFP incident-management end",
        "lat": coords[-1][1],
        "lon": coords[-1][0],
        "official_relative_km": OFFICIAL_END_KM - OFFICIAL_START_KM,
        "official_relative_m": OFFICIAL_SPAN_M,
        "reference": "NHAI RFP NHAI/PIU-Kancheepuram/O&M-NH-48/2022-23/01 pp.1-2: Km 13/800-107/091 span 93.291 km",
        **end,
        "residual_m": round(end["along_geometry_m"] - OFFICIAL_SPAN_M, 1),
        "linear_map_position_m": round(total, 1),
        "linear_map_error_vs_anchor_m": round(total - end["along_geometry_m"], 1),
    }
    absolute_residuals = [
        value["residual_m"]
        for key, value in anchors.items()
        if key != "endpoint_rfp_end"
    ]
    return {
        "point_count": len(coords),
        "start_lon_lat": coords[0],
        "end_lon_lat": coords[-1],
        "utm_length_m": round(total, 1),
        "haversine_length_m": round(haversine_length_m(coords), 1),
        "official_span_m": OFFICIAL_SPAN_M,
        "length_difference_m": round(total - OFFICIAL_SPAN_M, 1),
        "length_difference_pct": round((total - OFFICIAL_SPAN_M) / OFFICIAL_SPAN_M * 100.0, 3),
        "mean_spacing_per_official_km_m": round(total / (OFFICIAL_END_KM - OFFICIAL_START_KM), 1),
        "anchor_residuals_m": anchors,
        "max_abs_anchor_residual_m_excluding_endpoint": max(
            abs(value) for value in absolute_residuals
        ),
        "max_abs_anchor_residual_reference": "PIM, Nemili toll, Walajapet toll (FSR 104.900 basis), FSR NH46 junction; endpoint separately listed",
    }


def main() -> int:
    old_geojson = json.loads(OLD_GEOJSON.read_text(encoding="utf-8"))
    old_props = old_geojson["features"][0]["properties"]
    old_coords = old_geojson["features"][0]["geometry"]["coordinates"]
    calibrated = json.loads(CALIBRATED_ROUTE.read_text(encoding="utf-8"))
    route = calibrated["routes"][0]
    coords = route["geometry"]["coordinates"]
    if calibrated.get("code") != "Ok" or len(coords) < 2:
        raise SystemExit("calibrated OSRM route is not usable")

    old_eval = evaluate(old_coords)
    new_eval = evaluate(coords)

    # Earlier exploration appended an unsourced ~70 m synthetic start stub
    # [80.16115, 13.061286] to force the length close to the official span.
    # It is recorded here for transparency but rejected for the curated geometry.
    stub = [80.16115, 13.061286]
    stub_coords = [stub, *coords]
    stub_eval = evaluate(stub_coords)

    evidence: dict[str, Any] = {
        "schema": "golden-hour-m1-corridor-calibration/1",
        "generated_on": "2026-12-19",
        "corridor_id": "corridor-x",
        "official_chainage": {
            "start_km": OFFICIAL_START_KM,
            "end_km": OFFICIAL_END_KM,
            "span_km": round(OFFICIAL_END_KM - OFFICIAL_START_KM, 3),
            "source": "NHAI RFP NHAI/PIU-Kancheepuram/O&M-NH-48/2022-23/01 pp.1-2 (incident management Maduravoyal-Walajapet Km 13/800-107/091)",
            "supporting_dates": {
                "fsr_phase1_2011": "Feasibility Study Report, RITES/HW/6682-30/FSR/Executive Summary R3, February 2011: Poonamallee 13.800 km to Walajapet 106.800 km, 93 km; existing tolls Km 37.800 and 104.900",
                "eoi_2018": "NHAI RO Chennai 4th call EOI, bid submission 11.05.2018, Annexure-A/E p.12/p.18: toll plazas Km 37/8 and 104/990",
                "rfp_2022_23": "NHAI RFP: Km 13/800-107/091, span 93.291 km (predates FSR span by 0.291 km)",
            },
        },
        "inputs": {
            "provisional_geojson": {
                "path": "data/raw/derived/corridor_provisional_phase1.geojson",
                "sha256": sha256(OLD_GEOJSON),
                "source": "Phase 1 provisional OSRM car route between approximate geocoded endpoints",
            },
            "calibrated_osrm_route": {
                "path": "data/raw/derived/corridor_osrm_calibrated_raw.json",
                "sha256": sha256(CALIBRATED_ROUTE),
                "osrm_distance_m": route.get("distance"),
                "osrm_duration_s": route.get("duration"),
                "osrm_waypoints": [
                    {
                        "name": waypoint.get("name"),
                        "location": waypoint.get("location"),
                    }
                    for waypoint in calibrated.get("waypoints", [])
                ],
                "source": "Local OSRM v5.26.0 MLD / OSM Geofabrik Southern Zone snapshot 2026-12-16; car route between NH-48 mainline start and Walajapet off-ramp/mainline end",
            },
        },
        "root_cause": {
            "finding": "Phase 1 geometry length error (+3,821.8 m) and PIM anchor mismatch (-713.9 m vs uniform mapping) were caused mainly by start/end connector and off-ramp deviation on the old geocoded route, not only by ordinary NH-48 mainline distortion.",
            "old_route_breakdown": "Old 97.14 km OSRM route: 0-0.51 km EVR Periyar Salai (SHU86), 0.51-4.39 km Chennai Bengaluru Highway (SHU86), 4.39-5.70 km Mumbai Highway (NH48), 5.70-93.04 km NH48 mainline, 93.04-97.07 km off-ramp/NH40/local connectors, 97.07-97.14 km Vannivedu Road.",
            "evidence": "Local OSRM route steps for the Phase 1 endpoint pair; calibrated NH-48 mainline endpoints remove the ~3.9 km start approach and ~4.0 km end connector.",
        },
        "phase1_stored_properties_summary": {
            "note": "Values stored by Phase 1 in the provisional corridor.geojson (haversine length method); recomputed UTM values are in before_phase1_provisional.",
            "geometry_length_m": old_props.get("geometry_length_m"),
            "length_difference_m": old_props.get("length_difference_m"),
            "length_difference_pct": old_props.get("length_difference_pct"),
            "pim_projected_along_geometry_m": old_props.get("pim_anchor", {}).get("projected_along_geometry_m"),
            "pim_difference_from_uniform_m": old_props.get("pim_anchor", {}).get("difference_from_uniform_m"),
        },
        "before_phase1_provisional": old_eval,
        "after_calibrated_raw_osrm": new_eval,
        "rejected_synthetic_stub_variant": {
            "stub_lon_lat": stub,
            "note": "Unsourced ~70 m start stub explored earlier; produces length close to official span (93257.9 m) and small toll anchor residuals, but no official chainage marker or source supports the coordinate. Rejected for curated geometry to avoid fitting geometry to chainage.",
            "summary": {
                "point_count": stub_eval["point_count"],
                "utm_length_m": stub_eval["utm_length_m"],
                "length_difference_m": stub_eval["length_difference_m"],
                "anchor_residuals_m": {
                    key: value["residual_m"]
                    for key, value in stub_eval["anchor_residuals_m"].items()
                },
            },
        },
        "decision": {
            "regenerate_geometry": True,
            "regenerate_demand_points": True,
            "basis": "Raw OSRM mainline-to-mainline geometry reduces length difference from +3,821.8 m (+4.1%, Phase 1 stored haversine; +3,828.9 m UTM recomputation) to -103.2 m (-0.11%). Independent anchor residuals (UTM recomputation) fall from +560.9 to +776.5 m before to -213.8 to +1.8 m after; the PIM linear-mapping discrepancy falls from 713.9 m (stored; 742.1 m UTM recomputation) to 42.7 m. The unsourced stub is rejected.",
            "piecewise_calibration": "Not applied to demand points. Anchor residuals are near-uniform enough that piecewise knots would mostly absorb uncertain old/revised chainage bases (FSR 104.900/106.800 vs EOI 104.990 vs RFP 107.091) and OSM anchor offsets; demand points keep documented linear official-chainage mapping in UTM 44N.",
            "not_claimed": "Not an official NHAI alignment; not exact official chainage; no official chainage markers supplied.",
            "geometry_status": "osrm_calibrated_draft",
        },
        "preserved_provisional_artifact": "data/raw/derived/corridor_provisional_phase1.geojson",
        "assumptions_and_limits": [
            "Geometry is an OSRM car snapshot (OSM 2026-12-16), not an official NHAI design/alignment drawing.",
            "OSRM snaps start/end waypoints to the road network; snapped coordinates are recorded in the route waypoints.",
            "Anchor coordinates are independent OSM/PIM point locations; OSM nodes can be offset from exact plaza centres.",
            "FSR (2011) and EOI (2018) chainages predate the RFP (2022-23) span; residuals against old chainage bases are reported separately and not reconciled as official.",
            "No official black-spot dataset; black_spot remains NULL.",
        ],
    }
    OUT_EVIDENCE.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    anchors_public = {
        key: {
            "name": value["name"],
            "lat": value["lat"],
            "lon": value["lon"],
            "official_relative_km": value["official_relative_km"],
            "along_geometry_m": value["along_geometry_m"],
            "off_geometry_m": value["off_geometry_m"],
            "residual_m": value["residual_m"],
            "reference": value["reference"],
        }
        for key, value in new_eval["anchor_residuals_m"].items()
    }
    properties: dict[str, Any] = {
        "id": "corridor-x",
        "name": "NH-48 Maduravoyal-Walajapet (OSRM-calibrated draft)",
        "highway": "NH-48",
        "km_min": OFFICIAL_START_KM,
        "km_max": OFFICIAL_END_KM,
        "official_chainage_span_km": round(OFFICIAL_END_KM - OFFICIAL_START_KM, 3),
        "geometry_status": "osrm_calibrated_draft",
        "geometry_source": "OSRM car route geometry (local OSRM v5.26.0 MLD) between NH-48 mainline coordinates at Maduravoyal and Walajapet on OSM Geofabrik Southern Zone snapshot 2026-12-16; calibrated after Phase 1 connector/off-ramp root-cause investigation; NOT an official NHAI alignment.",
        "geometry_length_m": new_eval["utm_length_m"],
        "haversine_length_m": new_eval["haversine_length_m"],
        "official_span_m": OFFICIAL_SPAN_M,
        "length_difference_m": new_eval["length_difference_m"],
        "length_difference_pct": new_eval["length_difference_pct"],
        "start_description": "NH-48 mainline at Maduravoyal (OSRM-snapped start; approximate official km 13.800; exact start marker not supplied)",
        "end_description": "NH-48 mainline/off-ramp end near Walajapet (OSRM-snapped endpoint; approximate official km 107.091; exact end marker not supplied)",
        "start_coord_lon_lat": new_eval["start_lon_lat"],
        "end_coord_lon_lat": new_eval["end_lon_lat"],
        "pim_anchor": {
            "reference": "NHAI WSA PIM South Zone p.10, site Chennai to Vellore/NH48/50+800/LHS/Kancheepuram/Tamil Nadu",
            "lon": 79.8744,
            "lat": 12.9219,
            "official_km": 50.8,
            "official_span_fraction": round((50.8 - OFFICIAL_START_KM) / (OFFICIAL_END_KM - OFFICIAL_START_KM), 5),
            "projected_along_geometry_m": new_eval["anchor_residuals_m"]["nhai_pim_wayside_site"]["along_geometry_m"],
            "projected_distance_from_geometry_m": new_eval["anchor_residuals_m"]["nhai_pim_wayside_site"]["off_geometry_m"],
            "geometry_fraction": round(
                new_eval["anchor_residuals_m"]["nhai_pim_wayside_site"]["along_geometry_m"]
                / new_eval["utm_length_m"],
                5,
            ),
            "expected_along_geometry_if_uniform_scale_m": new_eval["anchor_residuals_m"]["nhai_pim_wayside_site"]["linear_map_position_m"],
            "difference_from_uniform_m": round(
                new_eval["anchor_residuals_m"]["nhai_pim_wayside_site"]["along_geometry_m"]
                - new_eval["anchor_residuals_m"]["nhai_pim_wayside_site"]["linear_map_position_m"],
                1,
            ),
            "along_geometry_residual_vs_chainage_m": new_eval["anchor_residuals_m"]["nhai_pim_wayside_site"]["residual_m"],
            "note": "Anchor used only as an independent location sanity check; chainage is not equated to OSRM/OSM distance.",
        },
        "anchors": anchors_public,
        "calibration": {
            "evidence_artifact": "data/raw/derived/m1_corridor_calibration.json",
            "preserved_provisional_geometry": "data/raw/derived/corridor_provisional_phase1.geojson",
            "preserved_provisional_sha256": sha256(OLD_GEOJSON),
            "mean_spacing_per_official_km_m": new_eval["mean_spacing_per_official_km_m"],
            "max_abs_anchor_residual_m_excluding_endpoint": new_eval["max_abs_anchor_residual_m_excluding_endpoint"],
            "piecewise_calibration_applied": False,
            "piecewise_calibration_note": "Linear official-chainage mapping retained; independent anchor residuals are reported and are not used to fit exact chainage.",
        },
        "supersedes": {
            "provisional_geometry_status": "provisional",
            "provisional_geometry_length_m_stored_haversine": old_props.get("geometry_length_m"),
            "provisional_geometry_length_m_utm_recomputed": old_eval["utm_length_m"],
            "provisional_length_difference_m_stored": old_props.get("length_difference_m"),
            "provisional_length_difference_pct_stored": old_props.get("length_difference_pct"),
            "provisional_pim_projected_along_m_stored": old_props.get("pim_anchor", {}).get("projected_along_geometry_m"),
            "provisional_pim_difference_from_uniform_m_stored": old_props.get("pim_anchor", {}).get("difference_from_uniform_m"),
            "provisional_anchor_residuals_m_utm_recomputed": {
                key: value["residual_m"]
                for key, value in old_eval["anchor_residuals_m"].items()
            },
            "superseded_on": "2026-12-19",
        },
        "assumptions": [
            "Official chainage range 13.800-107.091 km is taken from NHAI RFP reference NHAI/PIU-Kancheepuram/O&M-NH-48/2022-23/01 (incident management Maduravoyal-Walajapet, pp.1-2).",
            "Geometry is an OSRM car route between NH-48 mainline endpoints from local OSRM v5.26.0 MLD on the OSM Geofabrik Southern Zone snapshot 2026-12-16; NOT an official NHAI alignment.",
            "Calibrated geometry UTM 44N length differs from the official chainage span by -103.2 m (-0.11%). Residuals at independent anchors (PIM, toll plazas, FSR junction) are reported in properties.anchors; they are not presented as exact official chainage.",
            "Demand points at integer km 14..107 are placed by linearly mapping official chainage fraction onto this geometry (pipeline/corridor.py); no piecewise anchor fitting is applied and OSRM/OSM distance is never treated as official chainage.",
            "No official NHAI alignment geometry or official black-spot dataset was supplied; black_spot remains NULL. The Phase 1 provisional geometry is preserved separately.",
        ],
        "retrieved_on": "2026-12-19",
        "built_on": "2026-12-19",
    }
    geojson = {
        "type": "FeatureCollection",
        "name": "corridor-x osrm-calibrated draft NH-48 Maduravoyal-Walajapet",
        "features": [
            {
                "type": "Feature",
                "properties": properties,
                "geometry": {"type": "LineString", "coordinates": coords},
            }
        ],
    }
    OUT_GEOJSON.write_text(json.dumps(geojson, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print("old:", old_eval["utm_length_m"], old_eval["length_difference_m"], {k: v["residual_m"] for k, v in old_eval["anchor_residuals_m"].items()})
    print("new:", new_eval["utm_length_m"], new_eval["length_difference_m"], {k: v["residual_m"] for k, v in new_eval["anchor_residuals_m"].items()})
    print("stub:", stub_eval["utm_length_m"], {k: v["residual_m"] for k, v in stub_eval["anchor_residuals_m"].items()})
    print("wrote", OUT_EVIDENCE, OUT_GEOJSON)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
