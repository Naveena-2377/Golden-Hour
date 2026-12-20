"""Synthetic release databases for referral engine tests. Test helper, owner: M2 (WS2).

Writes a small SQLite file in a pytest tmp_path using db/v2/schema.sql. Every value is synthetic. No statewide
data, no real hospital and no real coordinate is used. Capabilities are given per hospital as
(status, evidence_ids) so each test states its own evidence exactly.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from pathlib import Path

from api.v2.release_manifest import REPO_ROOT

SCHEMA_SQL = (REPO_ROOT / "db" / "v2" / "schema.sql").read_text(encoding="utf-8")
DATASET = "statewide-001"
RULES = "2.0-draft-001"
TS = "2026-12-19T10:00:00Z"
ORIGIN_LAT, ORIGIN_LON = 13.0000, 80.0000
KM_PER_DEG_LAT = 111.0
CAPABILITY_ROWS = {
    "ct": ("CT scanner", "equipment", "count"),
    "mri": ("MRI scanner", "equipment", "count"),
    "emergency_department": ("Emergency department", "emergency", None),
}


def offset_lat(km: float) -> float:
    """Latitude km north of the synthetic origin. One degree of latitude is about 111 km."""
    return ORIGIN_LAT + km / KM_PER_DEG_LAT


def build_release(
    path: Path,
    hospitals: Iterable[dict],
    *,
    dataset_version: str = DATASET,
) -> Path:
    """Create one release database.

    Each hospital dict: hospital_id, km (distance north of origin), name, optional caps mapping
    capability_code -> (status, evidence_ids list). Evidence rows are created for every ID given.
    """
    if path.exists():
        path.unlink()
    conn = sqlite3.connect(path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_SQL)
        hospitals = list(hospitals)
        conn.execute(
            "INSERT INTO v2_dataset_release VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (dataset_version, "2.0.0", TS, None, "Tamil Nadu", 1, 1, len(hospitals), 0,
             "a" * 64, "{}", TS),
        )
        conn.execute(
            "INSERT INTO v2_source (source_id, source_name, filename, sha256, source_kind) "
            "VALUES ('SRC-SYN', 'Synthetic test source', 'synthetic.json', ?, 'other')",
            ("b" * 64,),
        )
        used = {code for h in hospitals for code in h.get("caps", {})}
        for code in sorted(used):
            label, category, unit = CAPABILITY_ROWS[code]
            conn.execute(
                "INSERT INTO v2_capability (capability_code, label, category, unit, description) "
                "VALUES (?,?,?,?,?)",
                (code, label, category, unit, "Synthetic test capability"),
            )
        evidence_seen: set[str] = set()
        for index, h in enumerate(hospitals, start=1):
            lat = offset_lat(h["km"])
            conn.execute(
                "INSERT INTO v2_hospital (hospital_id, name_en, name_ta, state, district, lat, lon, "
                "coordinates_verified, entrance_coordinates_verified, ownership, facility_type, "
                "speciality_type, system_of_medicine, registration_status, operational_status, "
                "phone_verified, identity_match_status, synthetic) "
                "VALUES (?,?,NULL,'Tamil Nadu','Synthetic',?,?,1,0,'gov','hospital','multi',"
                "'allopathic','verified','active',0,'resolved',1)",
                (h["hospital_id"], h["name"], lat, ORIGIN_LON),
            )
            conn.execute(
                "INSERT INTO v2_hospital_spatial_key (spatial_id, hospital_id) VALUES (?,?)",
                (index, h["hospital_id"]),
            )
            conn.execute(
                "INSERT INTO v2_hospital_spatial (spatial_id, min_lat, max_lat, min_lon, max_lon) "
                "VALUES (?,?,?,?,?)",
                (index, lat, lat, ORIGIN_LON, ORIGIN_LON),
            )
            for code, (status, evidence_ids) in h.get("caps", {}).items():
                conn.execute(
                    "INSERT INTO v2_hospital_capability (hospital_id, capability_code, status) VALUES (?,?,?)",
                    (h["hospital_id"], code, status),
                )
                for evidence_id in evidence_ids:
                    if evidence_id not in evidence_seen:
                        conn.execute(
                            "INSERT INTO v2_evidence (evidence_id, source_id, source_field, claim, verification) "
                            "VALUES (?, 'SRC-SYN', ?, 'synthetic claim', 'documented')",
                            (evidence_id, f"capability.{code}"),
                        )
                        evidence_seen.add(evidence_id)
                    # v2_evidence_link.status has no 'absent' value. An absent claim is linked as documented.
                    link_status = {"absent": "documented"}.get(status, status)
                    conn.execute(
                        "INSERT INTO v2_evidence_link (evidence_id, subject_type, subject_id, field_path, status) "
                        "VALUES (?, 'hospital_capability', ?, '', ?)",
                        (evidence_id, f"{h['hospital_id']}|{code}", link_status),
                    )
        conn.commit()
    finally:
        conn.close()
    return path
