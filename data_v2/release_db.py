"""SQLite writer for the statewide-001 release (data contract section 5).

Populated tables follow section 5. Deviations are deliberate and listed in the quality report:
- ``v2_district``: 38-row lookup so district foreign keys are enforced.
- ``v2_scheme_specialty`` is keyed by evidence row as well, because one hospital can have
  several TPA rows that each assert the same flag.
- ``v2_registry_link`` and ``v2_registry_facility``: one link row per registry record, and a
  facility row only for records that are not matched to a CSV hospital. ``referral_eligible``
  is fixed at 0 and ``is_hospital`` records the facility family.
- ``v2_availability``, ``v2_schedule`` and ``v2_schedule_interval`` are omitted: no source supports
  them in this release.
Blood-centre and contact tables exist and are empty, because no blood-centre or contact source
was released.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any

from data_v2.registry_link import HOSPITAL_FAMILY, referral_eligible

if TYPE_CHECKING:
    from data_v2.release import ReleaseData

DDL = """
CREATE TABLE v2_dataset_release (
    dataset_version TEXT PRIMARY KEY,
    schema_version TEXT NOT NULL CHECK (schema_version = '2.0.0'),
    generated_at TEXT NOT NULL,
    source_cutoff TEXT,
    state TEXT NOT NULL CHECK (state = 'Tamil Nadu'),
    demo INTEGER NOT NULL CHECK (demo IN (0, 1)),
    synthetic INTEGER NOT NULL CHECK (synthetic IN (0, 1))
);
CREATE TABLE v2_source (
    source_id TEXT PRIMARY KEY,
    source_name TEXT NOT NULL,
    filename TEXT NOT NULL UNIQUE,
    source_url TEXT,
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
    source_data_date TEXT,
    source_data_period TEXT,
    retrieved_at TEXT,
    access_terms TEXT,
    source_kind TEXT NOT NULL CHECK (source_kind IN (
        'official_registry', 'scheme_directory', 'government_order', 'hospital_website',
        'blood_centre_directory', 'osm', 'other'))
);
CREATE TABLE v2_district (
    district TEXT PRIMARY KEY
);
CREATE TABLE v2_evidence (
    evidence_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES v2_source (source_id),
    source_record_id TEXT,
    source_row_number INTEGER CHECK (source_row_number IS NULL OR source_row_number >= 1),
    source_page_number INTEGER CHECK (source_page_number IS NULL OR source_page_number >= 1),
    source_field TEXT NOT NULL,
    claim TEXT NOT NULL,
    source_data_date TEXT,
    retrieved_at TEXT,
    verified_at TEXT,
    verification TEXT NOT NULL CHECK (verification IN (
        'documented', 'human_verified', 'conflicting', 'unverified')),
    notes TEXT,
    CHECK (source_row_number IS NOT NULL OR source_page_number IS NOT NULL)
);
CREATE INDEX ix_evidence_source ON v2_evidence (source_id);
CREATE TABLE v2_hospital (
    hospital_id TEXT PRIMARY KEY,
    name_en TEXT NOT NULL,
    name_ta TEXT,
    state TEXT NOT NULL CHECK (state = 'Tamil Nadu'),
    district TEXT REFERENCES v2_district (district),
    address TEXT,
    pincode TEXT CHECK (pincode IS NULL OR pincode GLOB '[1-9][0-9][0-9][0-9][0-9][0-9]'),
    lat REAL CHECK (lat IS NULL OR (lat BETWEEN -90 AND 90)),
    lon REAL CHECK (lon IS NULL OR (lon BETWEEN -180 AND 180)),
    coordinate_source TEXT,
    coordinates_verified INTEGER NOT NULL CHECK (coordinates_verified IN (0, 1)),
    ownership TEXT NOT NULL CHECK (ownership IN ('gov', 'private', 'other', 'unknown')),
    facility_type TEXT NOT NULL CHECK (facility_type IN (
        'hospital', 'medical_college_hospital', 'district_hospital', 'sub_district_hospital',
        'phc', 'uphc', 'chc', 'nursing_home', 'maternity_home', 'specialty_hospital', 'clinic',
        'diagnostic_centre', 'laboratory', 'other', 'unknown')),
    facility_type_raw TEXT,
    speciality_type TEXT NOT NULL CHECK (speciality_type IN ('single', 'multi', 'other', 'unknown')),
    system_of_medicine TEXT NOT NULL CHECK (system_of_medicine IN (
        'allopathic', 'ayush', 'mixed', 'other', 'unknown')),
    system_of_medicine_raw TEXT,
    registration_status TEXT NOT NULL CHECK (registration_status IN (
        'verified', 'pending', 'rejected', 'unknown', 'conflicting')),
    registration_applied_date TEXT,
    operational_status TEXT NOT NULL CHECK (operational_status IN (
        'active', 'closed', 'unknown', 'conflicting')),
    phone_verified INTEGER NOT NULL CHECK (phone_verified IN (0, 1)),
    identity_match_status TEXT NOT NULL CHECK (identity_match_status IN (
        'resolved', 'review_required')),
    referral_eligible INTEGER NOT NULL CHECK (referral_eligible IN (0, 1)),
    synthetic INTEGER NOT NULL CHECK (synthetic = 0),
    alternate_names_json TEXT NOT NULL,
    conflicting_fields_json TEXT NOT NULL,
    missing_fields_json TEXT NOT NULL
);
CREATE INDEX ix_hospital_district ON v2_hospital (district);
CREATE INDEX ix_hospital_facility_type ON v2_hospital (facility_type);
CREATE INDEX ix_hospital_identity ON v2_hospital (identity_match_status);
CREATE TABLE v2_external_id (
    hospital_id TEXT NOT NULL REFERENCES v2_hospital (hospital_id),
    namespace TEXT NOT NULL,
    value TEXT NOT NULL,
    PRIMARY KEY (hospital_id, namespace, value)
);
CREATE TABLE v2_hospital_alias (
    hospital_id TEXT NOT NULL REFERENCES v2_hospital (hospital_id),
    alias TEXT NOT NULL,
    PRIMARY KEY (hospital_id, alias)
);
CREATE TABLE v2_blood_centre (
    blood_centre_id TEXT PRIMARY KEY,
    name_en TEXT NOT NULL,
    centre_type TEXT NOT NULL CHECK (centre_type IN (
        'blood_bank', 'blood_storage_centre', 'other', 'unknown')),
    associated_hospital_id TEXT REFERENCES v2_hospital (hospital_id),
    district TEXT REFERENCES v2_district (district),
    license_status TEXT NOT NULL CHECK (license_status IN (
        'documented_valid', 'documented_expired', 'unknown', 'conflicting'))
);
CREATE TABLE v2_contact (
    contact_id TEXT PRIMARY KEY,
    hospital_id TEXT REFERENCES v2_hospital (hospital_id),
    blood_centre_id TEXT REFERENCES v2_blood_centre (blood_centre_id),
    kind TEXT NOT NULL CHECK (kind IN (
        'hospital_general', 'emergency_department', 'ambulance', 'blood_bank', 'reception',
        'other_institutional')),
    channel TEXT NOT NULL CHECK (channel IN ('phone', 'email', 'website')),
    value TEXT NOT NULL,
    verification TEXT NOT NULL CHECK (verification IN (
        'source_listed_institutional', 'human_verified')),
    verified_at TEXT,
    CHECK ((hospital_id IS NULL) <> (blood_centre_id IS NULL))
);
CREATE INDEX ix_contact_kind ON v2_contact (kind);
CREATE TABLE v2_capability (
    capability_code TEXT PRIMARY KEY CHECK (capability_code GLOB '[a-z]*'),
    label TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN (
        'emergency', 'specialty', 'equipment', 'infrastructure', 'blood_service',
        'support_service')),
    unit TEXT,
    description TEXT NOT NULL
);
CREATE TABLE v2_hospital_capability (
    hospital_id TEXT NOT NULL REFERENCES v2_hospital (hospital_id),
    capability_code TEXT NOT NULL REFERENCES v2_capability (capability_code),
    status TEXT NOT NULL CHECK (status IN ('documented', 'absent', 'unknown', 'conflicting')),
    quantity INTEGER CHECK (quantity IS NULL OR quantity >= 0),
    coverage_type TEXT CHECK (coverage_type IS NULL OR coverage_type IN (
        'on_site', 'on_call', 'unknown')),
    last_verified_at TEXT,
    PRIMARY KEY (hospital_id, capability_code)
);
CREATE INDEX ix_hospital_capability_code ON v2_hospital_capability (capability_code);
CREATE INDEX ix_hospital_capability_status ON v2_hospital_capability (status);
CREATE TABLE v2_scheme_specialty (
    hospital_id TEXT NOT NULL REFERENCES v2_hospital (hospital_id),
    source_id TEXT NOT NULL REFERENCES v2_source (source_id),
    source_flag TEXT NOT NULL,
    listed INTEGER CHECK (listed IS NULL OR listed IN (0, 1)),
    evidence_id TEXT NOT NULL REFERENCES v2_evidence (evidence_id),
    PRIMARY KEY (hospital_id, evidence_id, source_flag)
);
CREATE INDEX ix_scheme_specialty_source ON v2_scheme_specialty (source_id);
CREATE INDEX ix_scheme_specialty_flag ON v2_scheme_specialty (source_flag, listed);
CREATE TABLE v2_designation (
    designation_id TEXT PRIMARY KEY,
    hospital_id TEXT NOT NULL REFERENCES v2_hospital (hospital_id),
    scheme TEXT NOT NULL,
    level INTEGER CHECK (level IS NULL OR level >= 1),
    status TEXT NOT NULL CHECK (status IN ('listed', 'not_listed', 'unknown', 'conflicting')),
    grade TEXT,
    tpa TEXT,
    directorate TEXT,
    edc_raw TEXT,
    edc_date_raw TEXT,
    source_year INTEGER CHECK (source_year IS NULL OR source_year >= 0)
);
CREATE INDEX ix_designation_hospital ON v2_designation (hospital_id);
CREATE TABLE v2_evidence_link (
    evidence_id TEXT NOT NULL REFERENCES v2_evidence (evidence_id),
    subject_type TEXT NOT NULL CHECK (subject_type IN (
        'hospital', 'designation', 'registry_facility')),
    subject_id TEXT NOT NULL,
    field_path TEXT NOT NULL,
    PRIMARY KEY (evidence_id, subject_type, subject_id, field_path)
);
CREATE INDEX ix_evidence_link_subject ON v2_evidence_link (subject_type, subject_id);
CREATE TABLE v2_identity_review (
    review_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES v2_source (source_id),
    source_record_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'resolved', 'rejected'))
);
CREATE TABLE v2_identity_review_candidate (
    review_id TEXT NOT NULL REFERENCES v2_identity_review (review_id),
    hospital_id TEXT NOT NULL REFERENCES v2_hospital (hospital_id),
    PRIMARY KEY (review_id, hospital_id)
);
CREATE INDEX ix_identity_review_candidate_hospital ON v2_identity_review_candidate (hospital_id);
CREATE TABLE v2_registry_link (
    record_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES v2_source (source_id),
    part INTEGER NOT NULL CHECK (part >= 1),
    page INTEGER NOT NULL CHECK (page >= 1),
    serial INTEGER NOT NULL CHECK (serial >= 1),
    linkage_status TEXT NOT NULL CHECK (linkage_status IN ('matched', 'ambiguous', 'unmatched')),
    linkage_reason TEXT NOT NULL,
    hospital_id TEXT REFERENCES v2_hospital (hospital_id),
    evidence_id TEXT NOT NULL UNIQUE REFERENCES v2_evidence (evidence_id),
    UNIQUE (part, serial),
    CHECK (linkage_status <> 'matched' OR hospital_id IS NOT NULL),
    CHECK (linkage_status = 'matched' OR hospital_id IS NULL)
);
CREATE INDEX ix_registry_link_status ON v2_registry_link (linkage_status);
CREATE INDEX ix_registry_link_hospital ON v2_registry_link (hospital_id);
CREATE TABLE v2_registry_facility (
    record_id TEXT PRIMARY KEY REFERENCES v2_registry_link (record_id),
    name TEXT,
    name_key TEXT,
    inspection_status_raw TEXT,
    registration_status TEXT NOT NULL CHECK (registration_status IN (
        'verified', 'pending', 'rejected', 'unknown')),
    address TEXT NOT NULL,
    district TEXT REFERENCES v2_district (district),
    district_reason TEXT NOT NULL,
    pincode TEXT,
    sector TEXT NOT NULL,
    system_of_medicine TEXT NOT NULL CHECK (system_of_medicine IN (
        'allopathic', 'ayush', 'mixed', 'other', 'unknown')),
    system_of_medicine_raw TEXT NOT NULL,
    type_text TEXT NOT NULL,
    specify_text TEXT NOT NULL,
    facility_type TEXT NOT NULL CHECK (facility_type IN (
        'hospital', 'medical_college_hospital', 'district_hospital', 'sub_district_hospital',
        'phc', 'uphc', 'chc', 'nursing_home', 'maternity_home', 'specialty_hospital', 'clinic',
        'diagnostic_centre', 'laboratory', 'other', 'unknown')),
    beds_reported INTEGER CHECK (beds_reported IS NULL OR beds_reported >= 0),
    applied_date TEXT,
    is_hospital INTEGER NOT NULL CHECK (is_hospital IN (0, 1)),
    referral_eligible INTEGER NOT NULL CHECK (referral_eligible = 0),
    operational_status TEXT NOT NULL CHECK (operational_status = 'unknown')
);
CREATE INDEX ix_registry_facility_district ON v2_registry_facility (district, facility_type);
CREATE INDEX ix_registry_facility_hospital ON v2_registry_facility (is_hospital);
CREATE TABLE v2_hospital_spatial_key (
    spatial_id INTEGER PRIMARY KEY,
    hospital_id TEXT NOT NULL UNIQUE REFERENCES v2_hospital (hospital_id)
);
CREATE VIRTUAL TABLE v2_hospital_spatial USING rtree(
    spatial_id, min_lat, max_lat, min_lon, max_lon
);
"""

_HOSPITAL_FAMILY_SQL = ", ".join(f"'{t}'" for t in sorted(HOSPITAL_FAMILY))


def _j(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def write_db(path: Path, data: ReleaseData) -> dict[str, Any]:
    """Create the release database from scratch. Returns row counts for the manifest."""
    if path.exists():
        path.unlink()
    connection = sqlite3.connect(str(path))
    counts: dict[str, int] = {}
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(DDL)
        with connection:
            _insert_all(connection, data, counts)
    finally:
        connection.close()
    return counts


def _insert_all(con: sqlite3.Connection, data: ReleaseData, counts: dict[str, int]) -> None:
    def many(table: str, sql: str, rows: list[tuple]) -> None:
        con.executemany(sql, rows)
        counts[table] = len(rows)

    many(
        "v2_dataset_release",
        "INSERT INTO v2_dataset_release VALUES (?, ?, ?, ?, ?, ?, ?)",
        [("statewide-001", "2.0.0", data.generated_at, None, "Tamil Nadu", 0, 0)],
    )
    many(
        "v2_source",
        "INSERT INTO v2_source VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (s["source_id"], s["source_name"], s["filename"], s["source_url"], s["sha256"],
             s["source_data_date"], s["source_data_period"], s["retrieved_at"],
             s["access_terms"], s["source_kind"])
            for s in data.sources
        ],
    )
    many("v2_district", "INSERT INTO v2_district VALUES (?)",
         [(d,) for d in sorted(_districts())])
    many(
        "v2_evidence",
        "INSERT INTO v2_evidence VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (e["evidence_id"], e["source_id"], e["source_record_id"], e["source_row_number"],
             e["source_page_number"], e["source_field"], e["claim"], e["source_data_date"],
             e["retrieved_at"], e["verified_at"], e["verification"], e["notes"])
            for e in data.evidence_all
        ],
    )
    hospitals = data.hospitals
    many(
        "v2_capability",
        "INSERT INTO v2_capability VALUES (?, ?, ?, ?, ?)",
        [(c["capability_code"], c["label"], c["category"], c["unit"], c["description"])
         for c in data.catalog],
    )
    many(
        "v2_hospital",
        "INSERT INTO v2_hospital VALUES (" + ", ".join(["?"] * 27) + ")",
        [_hospital_row(h) for h in hospitals],
    )
    many(
        "v2_hospital_alias",
        "INSERT INTO v2_hospital_alias VALUES (?, ?)",
        sorted({(h["hospital_id"], alias) for h in hospitals for alias in h["alternate_names"]}),
    )
    many(
        "v2_external_id",
        "INSERT INTO v2_external_id VALUES (?, ?, ?)",
        sorted({(h["hospital_id"], x["namespace"], x["value"])
                for h in hospitals for x in h["external_ids"]}),
    )
    counts["v2_hospital_capability"] = 0
    counts["v2_contact"] = 0
    counts["v2_blood_centre"] = 0
    _insert_specialties_and_designations(con, data, counts)
    _insert_links(con, data, counts)
    _insert_review_and_registry(con, data, counts)
    spatial = [
        (i + 1, h) for i, h in enumerate(h for h in hospitals if h["coordinates"] is not None)
    ]
    many("v2_hospital_spatial_key", "INSERT INTO v2_hospital_spatial_key VALUES (?, ?)",
         [(sid, h["hospital_id"]) for sid, h in spatial])
    many(
        "v2_hospital_spatial",
        "INSERT INTO v2_hospital_spatial VALUES (?, ?, ?, ?, ?)",
        [(sid, h["coordinates"]["lat"], h["coordinates"]["lat"], h["coordinates"]["lon"],
          h["coordinates"]["lon"]) for sid, h in spatial],
    )


def _districts() -> set[str]:
    from data_v2.districts import OFFICIAL_DISTRICTS

    return set(OFFICIAL_DISTRICTS)


def _hospital_row(h: dict[str, Any]) -> tuple:
    coords = h["coordinates"]
    return (
        h["hospital_id"], h["name"]["en"], h["name"]["ta"], h["state"], h["district"],
        h["address"], h["pincode"],
        None if coords is None else coords["lat"], None if coords is None else coords["lon"],
        h["coordinate_source"], int(h["coordinates_verified"]), h["ownership"],
        h["facility_type"], h["facility_type_raw"], h["speciality_type"],
        h["system_of_medicine"], h["system_of_medicine_raw"], h["registration_status"],
        h["registration_applied_date"], h["operational_status"], int(h["phone_verified"]),
        h["identity_match_status"], int(referral_eligible(h)), 0,
        _j(h["alternate_names"]), _j(h["conflicting_fields"]), _j(h["missing_fields"]),
    )


def _insert_specialties_and_designations(
    con: sqlite3.Connection, data: ReleaseData, counts: dict[str, int]
) -> None:
    specialty_rows: list[tuple] = []
    designation_rows: list[tuple] = []
    for h in data.hospitals:
        for spec in h["scheme_specialties"]:
            specialty_rows.append(
                (h["hospital_id"], spec["source_id"], spec["source_flag"],
                 None if spec["listed"] is None else int(spec["listed"]),
                 spec["evidence_ids"][0])
            )
        for index, des in enumerate(h["designations"], start=1):
            designation_rows.append(
                (f"{h['hospital_id']}:des{index:03d}", h["hospital_id"], des["scheme"],
                 des["level"], des["status"], des["grade"], des["tpa"], des["directorate"],
                 des["edc_raw"], des["edc_date_raw"], des["source_year"])
            )
    con.executemany("INSERT INTO v2_scheme_specialty VALUES (?, ?, ?, ?, ?)",
                    sorted(specialty_rows, key=lambda r: (r[0], r[4], r[2])))
    counts["v2_scheme_specialty"] = len(specialty_rows)
    con.executemany("INSERT INTO v2_designation VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    designation_rows)
    counts["v2_designation"] = len(designation_rows)


def _insert_links(con: sqlite3.Connection, data: ReleaseData, counts: dict[str, int]) -> None:
    links: set[tuple[str, str, str, str]] = set()
    for h in data.hospitals:
        for fe in h["field_evidence"]:
            for evidence_id in fe["evidence_ids"]:
                links.add((evidence_id, "hospital", h["hospital_id"], fe["field_path"]))
        for index, des in enumerate(h["designations"], start=1):
            for evidence_id in des["evidence_ids"]:
                links.add((evidence_id, "designation",
                           f"{h['hospital_id']}:des{index:03d}", "/designation"))
    con.executemany("INSERT INTO v2_evidence_link VALUES (?, ?, ?, ?)", sorted(links))
    counts["v2_evidence_link"] = len(links)


def _insert_review_and_registry(
    con: sqlite3.Connection, data: ReleaseData, counts: dict[str, int]
) -> None:
    reviews = data.identity_review
    con.executemany(
        "INSERT INTO v2_identity_review VALUES (?, ?, ?, ?, ?)",
        [(r["review_id"], r["source_id"], r["source_record_id"], r["reason"], r["status"])
         for r in reviews],
    )
    con.executemany(
        "INSERT INTO v2_identity_review_candidate VALUES (?, ?)",
        sorted({(r["review_id"], hid) for r in reviews for hid in r["candidate_hospital_ids"]}),
    )
    counts["v2_identity_review"] = len(reviews)

    infos = data.link.infos
    con.executemany(
        "INSERT INTO v2_registry_link VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(i["record_id"], i["source_id"], i["part"], i["page"], i["serial"],
          i["linkage_status"], i["linkage_reason"],
          i["hospital_ids"][0] if i["linkage_status"] == "matched" else None,
          i["evidence_id"]) for i in infos],
    )
    counts["v2_registry_link"] = len(infos)
    facility_rows = []
    for f in data.link.facilities:
        facility_rows.append(
            (f["record_id"], f["name"] or None, f["name_key"] or None, f["inspection_raw"],
             f["registration_status"], f["address"], f["district"], f["district_reason"],
             f["pincode"], f["sector"], f["system"], f["system_raw"], f["type_text"],
             f["specify_text"], f["facility_type"], f["beds_reported"], f["applied_date"],
             int(f["is_hospital"]), 0, "unknown")
        )
    con.executemany(
        "INSERT INTO v2_registry_facility VALUES (" + ", ".join(["?"] * 20) + ")",
        facility_rows,
    )
    counts["v2_registry_facility"] = len(facility_rows)
