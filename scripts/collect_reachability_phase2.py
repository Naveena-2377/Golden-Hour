"""Phase 2 local-OSRM reachability evidence for all curated draft hospitals.

For each hospital in data/curated/hospitals.csv, takes the three straight-line
nearest integer-km demand point positions on the calibrated corridor geometry
and calls local OSRM car routes (demand point -> hospital). Saves derived
evidence; it is a modelling snapshot, not a live or approved travel-time claim.

Run: python scripts/collect_reachability_phase2.py
"""

from __future__ import annotations

import csv
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline import corridor
from pipeline._common import haversine_m

HOSPITALS = ROOT / "data" / "curated" / "hospitals.csv"
DESIGNATIONS = ROOT / "data" / "curated" / "designations.csv"
GEOJSON = ROOT / "data" / "curated" / "corridor.geojson"
OUT = ROOT / "data" / "raw" / "derived" / "m1_osrm_reachability_phase2.json"
OSRM_URL = "http://127.0.0.1:5000"
OSRM_VERSION = "5.26.0 MLD (local OSRM)"
OSM_SNAPSHOT = "OSM Geofabrik Southern Zone snapshot 2026-12-16"
GENERATED_ON = "2026-12-19"
PROXY_THRESHOLD_MIN = 30.0  # analysis proxy only, not an approved rule


def main() -> int:
    definition = corridor.load_corridor_definition()
    geometry_path = corridor.resolve_geometry_path(definition)
    geometry_text = geometry_path.read_text(encoding="utf-8")
    coords = corridor.normalise_geojson_linestring(geometry_text)
    points = corridor.build_demand_points(definition, coords)
    # One position per integer km (F and R share the same lat/lon by design).
    positions = {
        int(point["km"]): {
            "point_id": point["id"],
            "km": int(point["km"]),
            "lat": float(point["lat"]),
            "lon": float(point["lon"]),
        }
        for point in points
        if point["direction"] == "F"
    }

    hospitals = list(csv.DictReader(HOSPITALS.open(encoding="utf-8")))
    designation_rows = list(csv.DictReader(DESIGNATIONS.open(encoding="utf-8")))
    designations_by_hospital: dict[str, list[dict[str, Any]]] = {}
    for row in designation_rows:
        designations_by_hospital.setdefault(row["hospital_id"], []).append(
            {"scheme": row["scheme"], "level": int(row["level"])}
        )

    session = requests.Session()
    session.trust_env = False  # ignore system HTTP(S)_PROXY for localhost OSRM
    started = time.time()
    hospital_entries: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for index, hospital in enumerate(hospitals, start=1):
        hid = hospital["id"]
        lat, lon = float(hospital["lat"]), float(hospital["lon"])
        nearest = sorted(
            positions.values(),
            key=lambda item: (haversine_m(lon, lat, item["lon"], item["lat"]), item["km"]),
        )[:3]
        routes: list[dict[str, Any]] = []
        for position in nearest:
            straight_km = haversine_m(
                position["lon"], position["lat"], lon, lat
            ) / 1000.0
            entry: dict[str, Any] = {
                "point_id": position["point_id"],
                "km": float(position["km"]),
                "straight_km": round(straight_km, 2),
            }
            url = (
                f"{OSRM_URL}/route/v1/driving/"
                f"{position['lon']:.7f},{position['lat']:.7f};{lon:.7f},{lat:.7f}"
                "?overview=false&steps=false&alternatives=false"
            )
            try:
                response = session.get(url, timeout=15)
                payload = response.json()
                if response.status_code != 200 or payload.get("code") != "Ok" or not payload.get("routes"):
                    entry["error"] = f"HTTP {response.status_code} code={payload.get('code')}"
                    failures.append({"hospital_id": hid, "point_id": position["point_id"], "error": entry["error"]})
                else:
                    route = payload["routes"][0]
                    duration_s = round(float(route["duration"]), 1)
                    entry.update(
                        {
                            "osrm_distance_m": round(float(route["distance"]), 1),
                            "osrm_duration_s": duration_s,
                            "osrm_min": round(duration_s / 60.0, 1),
                        }
                    )
            except Exception as exc:  # noqa: BLE001 - record evidence failure explicitly
                entry["error"] = f"{type(exc).__name__}: {exc}"
                failures.append({"hospital_id": hid, "point_id": position["point_id"], "error": entry["error"]})
            routes.append(entry)
        successful = [r for r in routes if "osrm_min" in r]
        best = min(successful, key=lambda r: r["osrm_min"]) if successful else None
        hospital_entries.append(
            {
                "id": hid,
                "name_en": hospital["name_en"],
                "ownership": hospital["ownership"],
                "designations": designations_by_hospital.get(hid, []),
                "lat": lat,
                "lon": lon,
                "routes": routes,
                "min_osrm_min": best["osrm_min"] if best else None,
                "min_osrm_point_id": best["point_id"] if best else None,
                "min_osrm_distance_m": best["osrm_distance_m"] if best else None,
                "within_30min_proxy": bool(best and best["osrm_min"] <= PROXY_THRESHOLD_MIN),
            }
        )
        if index % 20 == 0:
            print(f"  routed {index}/{len(hospitals)} ({time.time() - started:.1f}s)", flush=True)

    within = [h for h in hospital_entries if h["within_30min_proxy"]]
    reachable_durations = [h["min_osrm_min"] for h in hospital_entries if h["min_osrm_min"] is not None]
    output = {
        "schema": "golden-hour-m1-osrm-reachability-phase2/1",
        "generated_on": GENERATED_ON,
        "corridor_id": definition["id"],
        "geometry_file": "data/curated/corridor.geojson",
        "geometry_sha256": hashlib.sha256(geometry_path.read_bytes()).hexdigest(),
        "profile": f"car (local OSRM v{OSRM_VERSION}, {OSM_SNAPSHOT})",
        "osrm_url": OSRM_URL,
        "method": "For each hospital, the three straight-line nearest unique integer-km demand point positions (F/R share coordinates; F point id recorded) were routed by OSRM car from demand point to hospital with overview/steps disabled. Minimum OSRM duration is reported; 30-minute cut-off is an M1 analysis proxy, not an approved project rule.",
        "thresholds": {
            "analysis_proxy_min": PROXY_THRESHOLD_MIN,
            "note": "Not clinical or project approval; OSRM modelled durations are not field travel times.",
        },
        "summary": {
            "hospitals": len(hospital_entries),
            "routes_requested": sum(len(h["routes"]) for h in hospital_entries),
            "routes_succeeded": sum(
                1 for h in hospital_entries for r in h["routes"] if "osrm_min" in r
            ),
            "route_failures": len(failures),
            "hospitals_with_route": len(reachable_durations),
            "within_30min_proxy": len(within),
            "min_minutes": min(reachable_durations) if reachable_durations else None,
            "median_min_minutes": round(sorted(reachable_durations)[len(reachable_durations) // 2], 1) if reachable_durations else None,
            "max_minutes": max(reachable_durations) if reachable_durations else None,
        },
        "failures": failures,
        "hospitals": hospital_entries,
    }
    OUT.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"reachability: hospitals={len(hospital_entries)} routes={output['summary']['routes_requested']} "
        f"succeeded={output['summary']['routes_succeeded']} failures={len(failures)} "
        f"within_30min_proxy={len(within)} elapsed={time.time() - started:.1f}s"
    )
    print("wrote", OUT)
    return 0 if not failures else 2


if __name__ == "__main__":
    raise SystemExit(main())
