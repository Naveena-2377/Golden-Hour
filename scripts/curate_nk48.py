"""Curate the official Tamil Nadu NK48 directory snapshot (M1 Phase 2).

Reads the unchanged API snapshot from data/raw/nk48/, applies transparent
cleaning/validation/selection rules, preserves all raw rows and anomalies in
derived audit CSVs, links NK48 rows that match Phase 1 TAEI hospitals H001-H015
as separate NK48 designations, and creates new HK48-only candidate entities
H016+ for other active rows. Never marks coords_checked/phone_verified and
never asserts emergency capability from scheme membership.

Inputs:
  data/raw/nk48/nk48_hospitals_api_2026-12-19.json
  data/raw/derived/phase1_hospitals.csv
  data/raw/derived/phase1_designations.csv
  data/curated/corridor.geojson (calibrated draft geometry)

Outputs:
  data/raw/derived/nk48_hospitals_clean.csv       (all 773 rows + validation)
  data/raw/derived/nk48_excluded_rows.csv        (all rows excluded from active)
  data/raw/derived/nk48_anomaly_inventory.csv    (rows with data anomalies)
  data/raw/derived/nk48_active_candidates.csv    (120 active rows + mapping)
  data/raw/derived/nk48_selection_summary.json
  data/curated/hospitals.csv
  data/curated/designations.csv

Run: python scripts/curate_nk48.py
"""

from __future__ import annotations

import collections
import csv
import hashlib
import itertools
import json
import math
import re
import statistics
from pathlib import Path
from typing import Any

from pyproj import Transformer

ROOT = Path(__file__).resolve().parents[1]
RAW_JSON = ROOT / "data" / "raw" / "nk48" / "nk48_hospitals_api_2026-12-19.json"
PHASE1_HOSPITALS = ROOT / "data" / "raw" / "derived" / "phase1_hospitals.csv"
PHASE1_DESIGNATIONS = ROOT / "data" / "raw" / "derived" / "phase1_designations.csv"
CORRIDOR_GEOJSON = ROOT / "data" / "curated" / "corridor.geojson"

OUT_CLEAN = ROOT / "data" / "raw" / "derived" / "nk48_hospitals_clean.csv"
OUT_EXCLUDED = ROOT / "data" / "raw" / "derived" / "nk48_excluded_rows.csv"
OUT_ANOMALIES = ROOT / "data" / "raw" / "derived" / "nk48_anomaly_inventory.csv"
OUT_ACTIVE = ROOT / "data" / "raw" / "derived" / "nk48_active_candidates.csv"
OUT_SUMMARY = ROOT / "data" / "raw" / "derived" / "nk48_selection_summary.json"
OUT_HOSPITALS = ROOT / "data" / "curated" / "hospitals.csv"
OUT_DESIGNATIONS = ROOT / "data" / "curated" / "designations.csv"

RETRIEVED_ON = "2026-12-19"
API_URL = "https://chtn.cmchistn.com/api/v1/nk48-hospitals/?json=true"

TARGET_DISTRICTS = {
    "Chennai",
    "Chengalpattu",
    "Kancheepuram",
    "Tiruvallur",
    "Ranipet",
    "Vellore",
    "Tiruvannamalai",
    "Tirupattur",
}
DISTRICT_ALIASES = {
    "chennai": "Chennai",
    "chengalpattu": "Chengalpattu",
    "chengalpet": "Chengalpattu",
    "kancheepuram": "Kancheepuram",
    "kanchipuram": "Kancheepuram",
    "tiruvallur": "Tiruvallur",
    "thiruvallur": "Tiruvallur",
    "ranipet": "Ranipet",
    "vellore": "Vellore",
    "tiruvannamalai": "Tiruvannamalai",
    "thiruvannamalai": "Tiruvannamalai",
    "tirupattur": "Tirupattur",
    "thirupattur": "Tirupattur",
}

# NK48 directory row id (API id) -> existing Phase 1 TAEI entity (same facility
# identity by name and, except where flagged, nearby directory coordinate).
MATCHED_TO_PHASE1: dict[int, str] = {
    227: "H001",  # Madras Medical College / RGGGH campus; 110 m
    222: "H002",  # Govt Stanley Medical College Hospital; 83 m
    223: "H003",  # Govt Kilpauk Medical College Hospital; 175 m
    220: "H004",  # Govt Omandhurar Medical College & Hospital; 124 m, unresolved campus
    221: "H005",  # Govt Royapettah Hospital; directory coord ~3.2 km from OSM candidate (conflict)
    225: "H006",  # ICH Egmore; 304 m
    704: "H007",  # Government Peripheral Hospital Periyar Nagar; 60 m
    198: "H008",  # Chengalpet Medical College; 214 m
    244: "H009",  # Govt Hospital Sriperambudur; ~1.9 km from OSM Taluk Hospital candidate (conflict)
    247: "H010",  # Govt HQ Hospital Kancheepuram; 149 m
    246: "H011",  # Govt Hospital Walajabad; 73 m
    572: "H012",  # Govt HQ Hospital Wallajah; ~758 m from OSM candidate (conflict)
    417: "H013",  # Govt Medical College Hospital Vellore; 152 m
    168: "H014",  # Govt Hospital Ambur; 412 m
    169: "H015",  # Govt Gudiyatham Hospital; ~6.9 km from OSM candidate (conflict)
}

MATCH_NOTES: dict[int, str] = {
    221: "coordinate conflict: NK48 directory coordinate is ~3.2 km from Phase 1 OSM candidate; Phase 1 candidate retained in hospitals.csv, not silently swapped; NK48 Level 1 is separate from TAEI Level 2; verify campus and current designation",
    220: "Omandurar identity/campus/block unresolved; directory also has separate row 224 Govt Super Speciality Hospital, Omandur; NK48 Level 1 linked to H004 while TAEI Level 2 remains separate; human verification required before merging or relying on level",
    244: "identity/coordinate conflict: NK48 directory is ~1.9 km from Phase 1 OSM Taluk Hospital candidate; names differ slightly (Govt Hospital, Sriperambudur vs Sriperumbudur Taluk Hospital); verify whether same facility",
    572: "coordinate conflict: NK48 directory point is ~758 m from Phase 1 OSM hospital/blood-bank candidate (directory point sits near UPHC/Nithin's Clinic); Phase 1 candidate retained, not swapped; also check OSRM endpoint snapping",
    169: "coordinate conflict: NK48 directory point is ~6.9 km from Phase 1 OSM candidate; directory district Vellore vs name Gudiyatham; retain Phase 1 candidate and verify",
    168: "directory lists district Tirupattur and name Ambur/Vellore; ~412 m from Phase 1 OSM candidate; verify facility identity/district",
    227: "directory name Madras Medical College; ~110 m from Phase 1 RGGGH OSM candidate (same campus, verify entrance)",
    225: "ICH Egmore abbreviation; ~304 m from Phase 1 OSM candidate; nearby separate directory row 226 IOG Egmore is not merged",
}

TARGET_APPROX_CENTROID = (12.95, 79.95)  # only for quick km context; not a location claim

HOSPITAL_COLUMNS = (
    "id", "name_en", "name_ta", "lat", "lon", "address", "ownership",
    "phone", "phone_verified", "is_emergency", "coords_checked", "source", "source_date",
)
DESIGNATION_COLUMNS = (
    "hospital_id", "scheme", "level", "order_ref", "effective_on", "source",
)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalise_district(raw: Any) -> str:
    key = str(raw or "").strip().lower()
    return DISTRICT_ALIASES.get(key, str(raw or "").strip())


def parse_coordinate(raw: Any, kind: str) -> dict[str, Any]:
    """Parse directory coordinate strings, tolerating degree-mark/apostrophe noise."""
    text = str(raw if raw is not None else "").strip()
    result: dict[str, Any] = {
        "raw": text,
        "value": None,
        "valid": False,
        "precision_digits": 0,
        "reason": "",
    }
    if text == "" or text.lower() in {"none", "null", "-"}:
        result["reason"] = "blank_coordinate"
        return result
    cleaned = text.replace("'", "").replace("°", "").replace("N", "").replace("E", "").strip().rstrip(".")
    # Only accept plain decimal numbers; DMS strings are treated as invalid
    # rather than guessed.
    if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", cleaned):
        result["reason"] = "non_decimal_coordinate"
        return result
    value = float(cleaned)
    result["value"] = value
    if "." in cleaned:
        result["precision_digits"] = len(cleaned.split(".", 1)[1])
    lat_ok = 7.0 <= value <= 14.0
    lon_ok = 76.0 <= value <= 81.0
    bounds_ok = lat_ok if kind == "lat" else lon_ok
    if not bounds_ok:
        result["reason"] = "outside_tamil_nadu_bounds"
        return result
    result["valid"] = True
    return result


def load_corridor_projector():
    geojson = json.loads(CORRIDOR_GEOJSON.read_text(encoding="utf-8"))
    coords = geojson["features"][0]["geometry"]["coordinates"]
    transformer = Transformer.from_crs("EPSG:4326", "EPSG:32644", always_xy=True)
    points = [transformer.transform(float(lon), float(lat)) for lon, lat in coords]
    cumulative = [0.0]
    for first, second in itertools.pairwise(points):
        cumulative.append(cumulative[-1] + math.hypot(second[0] - first[0], second[1] - first[1]))

    def project(lat: float, lon: float) -> tuple[float, float]:
        x, y = transformer.transform(lon, lat)
        best_distance: float | None = None
        best_s = 0.0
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
            if best_distance is None or distance < best_distance:
                best_distance = distance
                best_s = s
        assert best_distance is not None
        return best_s, best_distance

    return project, cumulative[-1]


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def write_csv(path: Path, columns: tuple[str, ...] | list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in columns})


def main() -> int:
    snapshot = json.loads(RAW_JSON.read_text(encoding="utf-8"))
    raw_rows: list[dict[str, Any]] = snapshot["results"]
    if len(raw_rows) != int(snapshot.get("count", len(raw_rows))):
        raise SystemExit("NK48 snapshot count mismatch")
    project, corridor_length = load_corridor_projector()

    phase1_hospitals = list(csv.DictReader(PHASE1_HOSPITALS.open(encoding="utf-8")))
    phase1_designations = list(csv.DictReader(PHASE1_DESIGNATIONS.open(encoding="utf-8")))
    if len(phase1_hospitals) != 15 or len(phase1_designations) != 15:
        raise SystemExit("phase 1 archive must contain 15 hospitals and 15 TAEI designations")

    cleaned: list[dict[str, Any]] = []
    for row in raw_rows:
        lat_parsed = parse_coordinate(row.get("latitude"), "lat")
        lon_parsed = parse_coordinate(row.get("longitude"), "lon")
        coord_valid = lat_parsed["valid"] and lon_parsed["valid"]
        district_raw = str(row.get("district") or "")
        district = normalise_district(district_raw)
        directorate_raw = str(row.get("directorate") or "").strip()
        ownership = {"govt": "gov", "pvt": "private"}.get(directorate_raw.lower(), "")
        level_raw = str(row.get("level") or "").strip()
        level_match = re.fullmatch(r"level\s*([123])", level_raw, flags=re.IGNORECASE)
        level = int(level_match.group(1)) if level_match else None
        record: dict[str, Any] = {
            "raw_row": row.get("id"),
            "id": row.get("id"),
            "s_no": row.get("s_no"),
            "entity_code": str(row.get("entity_code") or "").strip(),
            "hospital_name_raw": str(row.get("hospital_name") or "").strip(),
            "district_raw": district_raw,
            "district_norm": district,
            "is_target_district": district in TARGET_DISTRICTS,
            "directorate_raw": directorate_raw,
            "ownership": ownership,
            "level_raw": level_raw,
            "level": level,
            "latitude_raw": lat_parsed["raw"],
            "longitude_raw": lon_parsed["raw"],
            "lat": lat_parsed["value"] if coord_valid else None,
            "lon": lon_parsed["value"] if coord_valid else None,
            "coord_valid": int(coord_valid),
            "coord_parse_note": ";".join(
                part for part in (lat_parsed["reason"], lon_parsed["reason"]) if part
            ),
            "precision_lat_digits": lat_parsed["precision_digits"],
            "precision_lon_digits": lon_parsed["precision_digits"],
            "created_on": row.get("created_on") or "",
            "updated_on": row.get("updated_on") or "",
            "tpa": row.get("tpa") or "",
            "distance_field": row.get("distance") if row.get("distance") is not None else "",
        }
        cleaned.append(record)

    # Duplicate entity codes across the whole directory.
    code_groups: dict[str, list[int]] = collections.defaultdict(list)
    for record in cleaned:
        if record["entity_code"]:
            code_groups[record["entity_code"]].append(int(record["id"]))
    duplicate_codes = {code: ids for code, ids in code_groups.items() if len(ids) > 1}

    # Shared identical valid coordinates across the whole directory.
    coord_groups: dict[tuple[float, float], list[int]] = collections.defaultdict(list)
    for record in cleaned:
        if record["coord_valid"]:
            coord_groups[(float(record["lat"]), float(record["lon"]))].append(int(record["id"]))
    shared_coords = {coord: ids for coord, ids in coord_groups.items() if len(ids) > 1}

    # District medians over valid coordinates in the raw district string group.
    district_medians: dict[str, tuple[float, float]] = {}
    for district in TARGET_DISTRICTS:
        values = [
            (float(r["lat"]), float(r["lon"]))
            for r in cleaned
            if r["coord_valid"] and r["district_norm"] == district
        ]
        if values:
            district_medians[district] = (
                statistics.median(v[0] for v in values),
                statistics.median(v[1] for v in values),
            )

    for record in cleaned:
        raw_id = int(record["id"])
        flags: list[str] = []
        exclusion: list[str] = []
        if not record["coord_valid"]:
            flags.append("invalid_coordinate")
            exclusion.append("invalid_coordinate")
        if record["ownership"] == "":
            flags.append("unmapped_ownership")
        if record["level"] is None:
            flags.append("unmapped_level")
        if record["district_raw"] != record["district_raw"].strip():
            flags.append("district_whitespace")
        if record["district_raw"] != record["district_norm"]:
            flags.append(f"district_normalized:{record['district_raw'].strip()!r}->{record['district_norm']}")
        if record["entity_code"] in duplicate_codes:
            other_ids = [other for other in duplicate_codes[record["entity_code"]] if other != raw_id]
            record["duplicate_entity_code_with"] = ";".join(str(x) for x in other_ids)
            flags.append("duplicate_entity_code:" + ",".join(str(x) for x in duplicate_codes[record["entity_code"]]))
        if record["coord_valid"]:
            key = (float(record["lat"]), float(record["lon"]))
            if key in shared_coords:
                record["shared_coordinate_with"] = ";".join(
                    str(x) for x in shared_coords[key] if x != raw_id
                )
                flags.append("shared_coordinate:" + ",".join(str(x) for x in shared_coords[key]))
                record["shared_coordinate_with"] = ";".join(
                    str(x) for x in shared_coords[key] if x != raw_id
                )
                exclusion.append("shared_identical_coordinate")
            if record["is_target_district"]:
                median = district_medians.get(record["district_norm"])
                if median:
                    distance_km = haversine_m(
                        float(record["lat"]), float(record["lon"]), median[0], median[1]
                    ) / 1000.0
                    record["district_median_distance_km"] = round(distance_km, 1)
                    if distance_km > 45.0:
                        flags.append(f"far_from_district_median:{distance_km:.1f}km")
                        exclusion.append("far_from_district_median_gt_45km")
                s_m, off_m = project(float(record["lat"]), float(record["lon"]))
                record["corridor_along_km"] = round(s_m / 1000.0, 3)
                record["corridor_offset_km"] = round(off_m / 1000.0, 3)
                record["corridor_chainage_fraction"] = round(s_m / corridor_length, 5)
            precision_min = min(record["precision_lat_digits"], record["precision_lon_digits"])
            record["precision_min_digits"] = precision_min
            if precision_min < 3:
                flags.append(f"low_coordinate_precision:{record['precision_lat_digits']}/{record['precision_lon_digits']}dp")
                exclusion.append("low_coordinate_precision_lt_3dp")
        else:
            record.setdefault("precision_min_digits", 0)

        if not record["is_target_district"]:
            exclusion.insert(0, "outside_target_districts")
        if not record["coord_valid"]:
            record["corridor_along_km"] = ""
            record["corridor_offset_km"] = ""
            record["corridor_chainage_fraction"] = ""
            record["district_median_distance_km"] = ""
            record["shared_coordinate_with"] = ""
            record["precision_min_digits"] = 0
        record["validation_flags"] = "; ".join(flags)
        record["exclusion_reasons"] = "; ".join(dict.fromkeys(exclusion))
        record["active_candidate"] = 0
        record["matched_hospital_id"] = ""
        record["proposed_hospital_id"] = ""

    active = [r for r in cleaned if not r["exclusion_reasons"]]
    by_id = {int(r["id"]): r for r in cleaned}
    missing_matches = [rid for rid in MATCHED_TO_PHASE1 if rid not in by_id or not by_id[rid]["active_candidate"]]
    # Set active flag before checking matches.
    for record in active:
        record["active_candidate"] = 1
    missing_matches = [
        rid for rid in MATCHED_TO_PHASE1
        if rid not in by_id or by_id[rid]["active_candidate"] != 1
    ]
    if missing_matches:
        raise SystemExit(f"matched NK48 rows not active: {missing_matches}")

    # Assign IDs: matched rows link to existing H001-H015; others get H016+.
    next_number = 16
    new_rows: list[dict[str, Any]] = []
    for record in sorted(active, key=lambda r: int(r["raw_row"])):
        raw_id = int(record["id"])
        if raw_id in MATCHED_TO_PHASE1:
            record["matched_hospital_id"] = MATCHED_TO_PHASE1[raw_id]
        else:
            record["proposed_hospital_id"] = f"H{next_number:03d}"
            next_number += 1
            new_rows.append(record)

    # Nearby facility pairs within 500 m among active candidates (straight line).
    for record in active:
        neighbours: list[str] = []
        for other in active:
            if other is record:
                continue
            distance = haversine_m(
                float(record["lat"]), float(record["lon"]),
                float(other["lat"]), float(other["lon"]),
            )
            if distance <= 500.0:
                other_label = other["matched_hospital_id"] or other["proposed_hospital_id"] or f"row{other['raw_row']}"
                neighbours.append(f"{other_label}(row {other['raw_row']})~{distance:.0f}m")
        record["nearby_active_within_500m"] = "; ".join(neighbours)
        if neighbours:
            note = "nearby active facility within 500 m: " + "; ".join(neighbours) + " (possible campus overlap/duplicate - verify, not merged)"
            record["validation_flags"] = (
                record["validation_flags"] + "; " if record["validation_flags"] else ""
            ) + "nearby_facility_500m"
            record["candidate_note"] = note
        else:
            record["candidate_note"] = ""
        if int(record["raw_row"]) in MATCH_NOTES:
            extra = "MATCH NOTE: " + MATCH_NOTES[int(record["raw_row"])]
            record["candidate_note"] = (
                extra if not record["candidate_note"] else extra + " | " + record["candidate_note"]
            )

    # Build curated hospitals: Phase 1 H001-H015 unchanged + new NK48-only H016+.
    hospitals: list[dict[str, Any]] = [dict(row) for row in phase1_hospitals]
    designation_rows: list[dict[str, Any]] = [dict(row) for row in phase1_designations]

    def nk48_order_ref(record: dict[str, Any]) -> str:
        return (
            f"Tamil Nadu NK48 directory row {record['id']} (entity_code {record['entity_code']}); "
            "G.O.(Ms) No.46 dated 03.02.2022 process/guidelines (no individual facility list); "
            "empanelment effective date not stated in extracted directory"
        )

    def nk48_designation_source(record: dict[str, Any]) -> str:
        note = record.get("candidate_note") or ""
        base = (
            f"NK48 official directory API row {record['id']} (s_no {record['s_no']}, entity_code {record['entity_code']}, "
            f"district {record['district_raw']!r}->{record['district_norm']}, directorate {record['directorate_raw']}, "
            f"level {record['level_raw']}); API created_on/updated_on {record['created_on']} / {record['updated_on']}; "
            f"snapshot retrieved {RETRIEVED_ON} from {API_URL}; directory-listed designation, not proof of current "
            "availability or clinical capability"
        )
        return base + (f"; {note}" if note else "")

    # NK48 designations for Phase 1 matched rows (including H004 via row 220).
    matched_records = sorted(
        (r for r in active if r["matched_hospital_id"]), key=lambda r: r["matched_hospital_id"]
    )
    for record in matched_records:
        designation_rows.append(
            {
                "hospital_id": record["matched_hospital_id"],
                "scheme": "NK48",
                "level": record["level"],
                "order_ref": nk48_order_ref(record),
                "effective_on": "",
                "source": nk48_designation_source(record),
            }
        )

    # New NK48-only entities H016+.
    for record in sorted(active, key=lambda r: int(r["raw_row"])):
        hospital_id = record["proposed_hospital_id"]
        if not hospital_id:
            continue
        if hospital_id in {row["id"] for row in hospitals}:
            raise SystemExit(f"duplicate generated id {hospital_id}")
        flags_note = record.get("candidate_note") or ""
        source = (
            f"NK48 official directory API row {record['id']} (s_no {record['s_no']}, entity_code {record['entity_code']}, "
            f"district {record['district_raw']!r}->{record['district_norm']}, directorate {record['directorate_raw']}, "
            f"level {record['level_raw']}); coordinates directory-listed only, not map-verified; snapshot retrieved "
            f"{RETRIEVED_ON} from {API_URL}; API created_on/updated_on {record['created_on']} / {record['updated_on']}; "
            "coordinates unverified; emergency service not asserted from scheme membership"
        )
        if flags_note:
            source += f"; {flags_note}"
        hospitals.append(
            {
                "id": hospital_id,
                "name_en": record["hospital_name_raw"],
                "name_ta": "",
                "lat": f"{float(record['lat']):.7f}".rstrip("0").rstrip(".") if "." in f"{float(record['lat']):.7f}" else str(record["lat"]),
                "lon": f"{float(record['lon']):.7f}".rstrip("0").rstrip(".") if "." in f"{float(record['lon']):.7f}" else str(record["lon"]),
                "address": "",
                "ownership": record["ownership"],
                "phone": "",
                "phone_verified": 0,
                "is_emergency": 0,
                "coords_checked": 0,
                "source": source,
                "source_date": RETRIEVED_ON,
            }
        )
        designation_rows.append(
            {
                "hospital_id": hospital_id,
                "scheme": "NK48",
                "level": record["level"],
                "order_ref": nk48_order_ref(record),
                "effective_on": "",
                "source": nk48_designation_source(record),
            }
        )

    # Keep ID ordering and verify uniqueness/coverage.
    hospitals.sort(key=lambda row: row["id"])
    designation_rows.sort(key=lambda row: (row["hospital_id"], 0 if row["scheme"] == "TAEI" else 1))
    hospital_ids = [row["id"] for row in hospitals]
    if len(hospital_ids) != len(set(hospital_ids)):
        raise SystemExit("duplicate hospital ids generated")
    if len(designation_rows) != 15 + len(active):
        raise SystemExit("unexpected designation count")
    designation_keys = {(row["hospital_id"], row["scheme"]) for row in designation_rows}
    if len(designation_keys) != len(designation_rows):
        raise SystemExit("duplicate hospital/scheme designation generated")

    # CSV output columns for derived files.
    clean_columns = [
        "raw_row", "id", "s_no", "entity_code", "hospital_name_raw", "district_raw", "district_norm",
        "is_target_district", "directorate_raw", "ownership", "level_raw", "level",
        "latitude_raw", "longitude_raw", "lat", "lon", "coord_valid", "coord_parse_note",
        "precision_lat_digits", "precision_lon_digits", "precision_min_digits",
        "corridor_along_km", "corridor_offset_km", "corridor_chainage_fraction",
        "district_median_distance_km", "shared_coordinate_with", "duplicate_entity_code_with",
        "validation_flags", "exclusion_reasons", "active_candidate", "matched_hospital_id",
        "proposed_hospital_id", "nearby_active_within_500m", "candidate_note", "tpa",
        "distance_field", "created_on", "updated_on",
    ]
    write_csv(OUT_CLEAN, clean_columns, cleaned)
    write_csv(OUT_EXCLUDED, clean_columns, [r for r in cleaned if not r["active_candidate"]])
    write_csv(
        OUT_ANOMALIES,
        clean_columns,
        [r for r in cleaned if r["validation_flags"]],
    )
    write_csv(OUT_ACTIVE, clean_columns, sorted(active, key=lambda r: int(r["raw_row"])))
    write_csv(OUT_HOSPITALS, HOSPITAL_COLUMNS, hospitals)
    write_csv(OUT_DESIGNATIONS, DESIGNATION_COLUMNS, designation_rows)

    # Summary.
    active_counts = collections.Counter()
    for record in active:
        active_counts[f"{record['district_norm']}/{record['ownership']}/L{record['level']}"] += 1
    exclusion_counts = collections.Counter()
    for record in cleaned:
        if record["active_candidate"]:
            continue
        if not record["coord_valid"]:
            exclusion_counts["invalid_coordinate"] += 1
        elif not record["is_target_district"]:
            exclusion_counts["outside_target_districts"] += 1
        else:
            for reason in str(record["exclusion_reasons"]).split("; "):
                exclusion_counts[reason] += 1
    summary = {
        "schema": "golden-hour-m1-nk48-selection/1",
        "generated_on": RETRIEVED_ON,
        "raw_snapshot": {
            "path": "data/raw/nk48/nk48_hospitals_api_2026-12-19.json",
            "sha256": sha256(RAW_JSON),
            "bytes": RAW_JSON.stat().st_size,
            "url": API_URL,
            "retrieved_on": RETRIEVED_ON,
            "count_field": snapshot.get("count"),
            "rows": len(raw_rows),
            "table_headers": snapshot.get("table_headers"),
            "api_timestamps": ["2026-06-25 12:31:23"],
        },
        "cleaning_rules": {
            "district_normalisation": "trim whitespace + case-insensitive aliases (Chengalpet->Chengalpattu, Kanchipuram->Kancheepuram, Thiruvallur->Tiruvallur, Thiruvannamalai->Tiruvannamalai, Thirupattur->Tirupattur)",
            "ownership": "directorate Govt/GOVT -> gov; Pvt/PVT -> private",
            "level": "Level 1/2/3 -> integer 1/2/3",
            "target_districts": sorted(TARGET_DISTRICTS),
            "active_candidate": "valid Tamil Nadu coordinate AND target district AND coordinate precision >=3 decimals on both axes AND not a shared/identical coordinate with another row AND <=45 km from district valid-coordinate median",
            "excluded_from_active": "invalid/out-of-bounds/non-decimal coordinate; outside target districts; low precision (<3 decimal places); shared identical coordinate; far from district median (>45 km)",
            "no_capability_inference": "NK48 directory membership only records scheme/level; no emergency capability, trauma readiness, phone or current availability is inferred. NK48-only hospital rows keep is_emergency=0 (not asserted).",
            "dedupe": "NK48 rows 227,222,223,220,221,225,704,198,244,247,246,572,417,168,169 linked as separate NK48 designations to existing Phase 1 H001-H015; all other active rows get new H016+ entities. Omandurar row 224, IOG row 226 and other nearby facilities are not merged without human check.",
        },
        "counts": {
            "raw_rows": len(raw_rows),
            "valid_coords": sum(1 for r in cleaned if r["coord_valid"]),
            "invalid_coords": sum(1 for r in cleaned if not r["coord_valid"]),
            "target_district_valid": sum(1 for r in cleaned if r["coord_valid"] and r["is_target_district"]),
            "target_district_valid_excluded_anomaly": sum(
                1 for r in cleaned if r["coord_valid"] and r["is_target_district"] and not r["active_candidate"]
            ),
            "active_nk48_rows": len(active),
            "matched_to_phase1": len(matched_records),
            "new_hospitals": len(new_rows),
            "total_curated_hospitals": len(hospitals),
            "total_designations": len(designation_rows),
            "active_by_district_ownership_level": dict(sorted(active_counts.items())),
            "exclusions_among_target_district_valid": dict(sorted(exclusion_counts.items())),
        },
        "duplicate_entity_codes_in_raw": duplicate_codes,
        "shared_coordinates_in_raw_target_and_elsewhere_count": len(shared_coords),
        "match_map": MATCHED_TO_PHASE1,
        "hold_or_excluded_target_district_valid_rows": [
            {
                "raw_row": r["raw_row"],
                "entity_code": r["entity_code"],
                "hospital_name_raw": r["hospital_name_raw"],
                "district_norm": r["district_norm"],
                "latitude_raw": r["latitude_raw"],
                "longitude_raw": r["longitude_raw"],
                "level": r["level_raw"],
                "exclusion_reasons": r["exclusion_reasons"],
                "validation_flags": r["validation_flags"],
            }
            for r in cleaned
            if r["coord_valid"] and r["is_target_district"] and not r["active_candidate"]
        ],
        "invalid_coordinate_rows": [
            {
                "raw_row": r["raw_row"],
                "entity_code": r["entity_code"],
                "hospital_name_raw": r["hospital_name_raw"],
                "district_raw": r["district_raw"],
                "latitude_raw": r["latitude_raw"],
                "longitude_raw": r["longitude_raw"],
                "coord_parse_note": r["coord_parse_note"],
            }
            for r in cleaned
            if not r["coord_valid"]
        ],
        "artifacts": {
            "clean": "data/raw/derived/nk48_hospitals_clean.csv",
            "excluded": "data/raw/derived/nk48_excluded_rows.csv",
            "anomalies": "data/raw/derived/nk48_anomaly_inventory.csv",
            "active": "data/raw/derived/nk48_active_candidates.csv",
            "hospitals_csv": "data/curated/hospitals.csv",
            "designations_csv": "data/curated/designations.csv",
            "phase1_archive_hospitals": "data/raw/derived/phase1_hospitals.csv",
            "phase1_archive_designations": "data/raw/derived/phase1_designations.csv",
        },
    }
    OUT_SUMMARY.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(
        f"NK48: raw={len(raw_rows)} valid={summary['counts']['valid_coords']} "
        f"invalid={summary['counts']['invalid_coords']} active={len(active)} "
        f"matched={len(matched_records)} new={len(new_rows)} "
        f"hospitals={len(hospitals)} designations={len(designation_rows)}"
    )
    print("excluded target-district valid:", len(summary["hold_or_excluded_target_district_valid_rows"]))
    for item in summary["hold_or_excluded_target_district_valid_rows"]:
        print("  ", item["raw_row"], item["district_norm"], item["hospital_name_raw"][:40], "|", item["exclusion_reasons"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
