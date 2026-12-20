"""Tests for api/v2/repository.py and api/v2/database.py against a small seeded release database.

The seed is hand-written SQL (synthetic values only). The importer-based tests live in test_importer.py.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from api.v2.database import SCHEMA_PATH, DatabaseNotReady, connection
from api.v2.repository import SqliteHospitalRepository
from core_v2.errors import DatasetVersionMismatch, HospitalNotFound, InvalidRequest
from core_v2.geo import haversine_m
from core_v2.interfaces import HospitalRepository

VERSION = "statewide-001"
DOMAIN_SCHEMA = Path(__file__).resolve().parents[2] / "contracts" / "v2" / "domain.schema.json"
HOSPITAL_COLUMNS = (
    "hospital_id, name_en, state, district, lat, lon, coordinates_verified, entrance_coordinates_verified, "
    "ownership, facility_type, speciality_type, system_of_medicine, registration_status, operational_status, "
    "phone_verified, identity_match_status, synthetic"
)


def _hospital(hospital_id: str, lat: float | None, lon: float | None, **extra: object) -> dict[str, object]:
    base: dict[str, object] = {
        "hospital_id": hospital_id,
        "name_en": f"SYNTHETIC {hospital_id}",
        "state": "Tamil Nadu",
        "district": "SYNTHETIC DISTRICT",
        "lat": lat,
        "lon": lon,
        "coordinates_verified": 1 if lat is not None else 0,
        "entrance_coordinates_verified": 0,
        "ownership": "gov",
        "facility_type": "hospital",
        "speciality_type": "unknown",
        "system_of_medicine": "unknown",
        "registration_status": "unknown",
        "operational_status": "unknown",
        "phone_verified": 0,
        "identity_match_status": "resolved",
        "synthetic": 1,
    }
    base.update(extra)
    return base


def _seed(path: Path) -> None:
    """Write a small synthetic release database. Hospitals: A, B (usable), R (review), F (no coordinates)."""
    manifest = {
        "version": VERSION, "schema_version": "2.0.0", "generated_at": "2026-12-19T10:00:00Z",
        "source_cutoff": None, "hospital_count": 4, "district_count": 1, "synthetic": True, "demo": True,
        "assets": [],
    }
    with connection(path) as conn:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.execute("BEGIN")
        conn.execute(
            "INSERT INTO v2_dataset_release (dataset_version, schema_version, generated_at, source_cutoff, state, "
            "demo, synthetic, hospital_count, district_count, content_sha256, manifest_json, activated_at) "
            "VALUES (?, '2.0.0', '2026-12-19T10:00:00Z', NULL, 'Tamil Nadu', 1, 1, 4, 1, ?, ?, '2026-12-19T10:00:00Z')",
            (VERSION, "a" * 64, json.dumps(manifest)),
        )
        conn.execute(
            "INSERT INTO v2_source (source_id, source_name, filename, sha256, retrieved_at, source_kind) "
            "VALUES ('SRC-SYN', 'SYNTHETIC source registry', 'synthetic.csv', ?, '2026-12-19T10:00:00Z', 'other')",
            ("b" * 64,),
        )
        for evidence_id, verification in (("EV-SYN-001", "documented"), ("EV-SYN-003", "conflicting")):
            conn.execute(
                "INSERT INTO v2_evidence (evidence_id, source_id, source_field, claim, verification, retrieved_at) "
                "VALUES (?, 'SRC-SYN', 'capability', 'synthetic claim', ?, '2026-12-19T10:00:00Z')",
                (evidence_id, verification),
            )
        conn.executemany(
            "INSERT INTO v2_capability (capability_code, label, category, unit, description) VALUES (?, ?, ?, NULL, ?)",
            [
                ("emergency_department", "Emergency department", "emergency", "synthetic"),
                ("ct", "CT scanner", "equipment", "synthetic"),
            ],
        )
        conn.execute(
            "INSERT INTO v2_schedule (schedule_id, owner_kind, owner_key, timezone, always_open) "
            "VALUES (1, 'hospital_capability', 'SYN-H-B|emergency_department', 'Asia/Kolkata', 0)"
        )
        conn.execute(
            "INSERT INTO v2_schedule_interval (schedule_id, weekday, opens_at, closes_at, end_day_offset) "
            "VALUES (1, 1, '20:00', '08:00', 1)"
        )
        conn.executemany(
            f"INSERT INTO v2_hospital ({HOSPITAL_COLUMNS}) VALUES (:hospital_id, :name_en, :state, :district, :lat, "
            ":lon, :coordinates_verified, :entrance_coordinates_verified, :ownership, :facility_type, "
            ":speciality_type, :system_of_medicine, :registration_status, :operational_status, :phone_verified, "
            ":identity_match_status, :synthetic)",
            [
                _hospital("SYN-H-A", 13.0, 80.2),
                _hospital("SYN-H-B", 13.01, 80.21),
                _hospital("SYN-H-R", 13.001, 80.201, identity_match_status="review_required"),
                _hospital("SYN-H-F", None, None, ownership="unknown"),
            ],
        )
        conn.executemany(
            "INSERT INTO v2_hospital_capability (hospital_id, capability_code, status, quantity, schedule_id) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                ("SYN-H-A", "emergency_department", "documented", None, None),
                ("SYN-H-A", "ct", "absent", None, None),
                ("SYN-H-B", "emergency_department", "documented", None, 1),
                ("SYN-H-B", "ct", "documented", 1, None),
            ],
        )
        conn.executemany(
            "INSERT INTO v2_evidence_link (evidence_id, subject_type, subject_id, field_path) VALUES (?, ?, ?, '')",
            [
                ("EV-SYN-001", "hospital", "SYN-H-A"),
                ("EV-SYN-001", "hospital", "SYN-H-B"),
                ("EV-SYN-001", "hospital_capability", "SYN-H-A|ct"),
                ("EV-SYN-001", "schedule", "SYN-H-B|emergency_department"),
                ("EV-SYN-003", "hospital", "SYN-H-R"),
            ],
        )
        spatial = [("SYN-H-A", 13.0, 80.2), ("SYN-H-B", 13.01, 80.21), ("SYN-H-R", 13.001, 80.201)]
        for spatial_id, (hospital_id, lat, lon) in enumerate(spatial, start=1):
            conn.execute(
                "INSERT INTO v2_hospital_spatial_key (spatial_id, hospital_id) VALUES (?, ?)", (spatial_id, hospital_id)
            )
            conn.execute(
                "INSERT INTO v2_hospital_spatial (spatial_id, min_lat, max_lat, min_lon, max_lon) VALUES (?, ?, ?, ?, ?)",
                (spatial_id, lat, lat, lon, lon),
            )
        conn.execute("COMMIT")


@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "tamil_nadu_hospitals.db"
    _seed(path)
    return path


@pytest.fixture()
def repo(db_path: Path) -> SqliteHospitalRepository:
    return SqliteHospitalRepository(db_path)


def test_repository_satisfies_core_protocol(repo: SqliteHospitalRepository) -> None:
    assert isinstance(repo, HospitalRepository)


def test_get_returns_wire_hospital_with_capability_status(repo: SqliteHospitalRepository) -> None:
    hospital = repo.get("SYN-H-A")
    assert hospital["hospital_id"] == "SYN-H-A"
    assert hospital["coordinates"] == {"lat": 13.0, "lon": 80.2}
    assert hospital["availability"] == []
    ct = next(c for c in hospital["capabilities"] if c["capability_code"] == "ct")
    assert ct["status"] == "absent"
    assert ct["evidence_ids"] == ["EV-SYN-001"]


def test_get_projects_schedule_with_overnight_interval(repo: SqliteHospitalRepository) -> None:
    hospital = repo.get("SYN-H-B")
    ed = next(c for c in hospital["capabilities"] if c["capability_code"] == "emergency_department")
    assert ed["schedule"] == {
        "timezone": "Asia/Kolkata",
        "always_open": False,
        "weekly_hours": [{"weekday": 1, "opens_at": "20:00", "closes_at": "08:00"}],
        "evidence_ids": ["EV-SYN-001"],
    }


def test_get_keeps_null_coordinate_hospital_in_directory(repo: SqliteHospitalRepository) -> None:
    hospital = repo.get("SYN-H-F")
    assert hospital["coordinates"] is None
    assert hospital["ownership"] == "other"  # dataset 'unknown' projects to the wire enum 'other'


def test_get_unknown_hospital_raises(repo: SqliteHospitalRepository) -> None:
    with pytest.raises(HospitalNotFound):
        repo.get("SYN-H-NOPE")


def test_get_with_other_version_raises_mismatch(repo: SqliteHospitalRepository) -> None:
    with pytest.raises(DatasetVersionMismatch) as excinfo:
        repo.get("SYN-H-A", dataset_version="demo-999")
    assert excinfo.value.details == {"active": VERSION}
    assert repo.get("SYN-H-A", dataset_version=VERSION)["hospital_id"] == "SYN-H-A"


def test_wire_hospital_validates_against_domain_schema(repo: SqliteHospitalRepository) -> None:
    jsonschema = pytest.importorskip("jsonschema")
    domain = json.loads(DOMAIN_SCHEMA.read_text(encoding="utf-8"))
    schema = {"$ref": "#/$defs/hospital", "$defs": domain["$defs"]}
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER)
    for hospital_id in ("SYN-H-A", "SYN-H-B", "SYN-H-F"):
        validator.validate(repo.get(hospital_id))


def test_spatial_search_excludes_null_coordinates_and_review_hospitals(repo: SqliteHospitalRepository) -> None:
    results = repo.search({"lat": 13.0, "lon": 80.2}, {"max_distance_m": 100_000})
    ids = [h["hospital_id"] for h in results]
    assert "SYN-H-F" not in ids
    assert "SYN-H-R" not in ids
    assert ids == ["SYN-H-A", "SYN-H-B"]
    assert repo.get("SYN-H-R")["hospital_id"] == "SYN-H-R"  # still available by id


def test_spatial_search_orders_nearest_first_and_respects_radius(repo: SqliteHospitalRepository) -> None:
    origin = {"lat": 13.0102, "lon": 80.2102}
    results = repo.search(origin, {"max_distance_m": 100_000})
    distances = [haversine_m(origin["lat"], origin["lon"], h["coordinates"]["lat"], h["coordinates"]["lon"])
                 for h in results]
    assert [h["hospital_id"] for h in results] == ["SYN-H-B", "SYN-H-A"]
    assert distances == sorted(distances)
    # A is about 1.5 km from the origin; a 1 km radius keeps only B.
    assert [h["hospital_id"] for h in repo.search(origin, {"max_distance_m": 1_000})] == ["SYN-H-B"]


def test_spatial_search_limit_and_version_check(repo: SqliteHospitalRepository) -> None:
    results = repo.search({"lat": 13.0, "lon": 80.2}, {"max_distance_m": 100_000, "limit": 1})
    assert [h["hospital_id"] for h in results] == ["SYN-H-A"]
    with pytest.raises(DatasetVersionMismatch):
        repo.search({"lat": 13.0, "lon": 80.2}, {"dataset_version": "other"})


@pytest.mark.parametrize(
    ("origin", "constraints"),
    [
        ({"lat": 91.0, "lon": 80.0}, {}),
        ({"lat": 13.0}, {}),
        ({"lat": 13.0, "lon": 80.0}, {"max_distance_m": 0}),
        ({"lat": 13.0, "lon": 80.0}, {"max_distance_m": 10_000_000}),
        ({"lat": 13.0, "lon": 80.0}, {"limit": 0}),
    ],
)
def test_spatial_search_rejects_invalid_input(repo: SqliteHospitalRepository, origin, constraints) -> None:
    with pytest.raises(InvalidRequest):
        repo.search(origin, constraints)


def test_get_evidence_returns_only_requested_rows(repo: SqliteHospitalRepository) -> None:
    rows = repo.get_evidence(["EV-SYN-003", "EV-UNKNOWN"])
    assert [r["evidence_id"] for r in rows] == ["EV-SYN-003"]
    assert rows[0]["verification"] == "conflicting"
    assert rows[0]["source_name"] == "SYNTHETIC source registry"
    assert rows[0]["published_at"] is None
    assert repo.get_evidence([]) == []


def test_get_manifest_returns_active_release(repo: SqliteHospitalRepository) -> None:
    manifest = repo.get_manifest()
    assert manifest["version"] == VERSION
    assert manifest["hospital_count"] == 4
    assert repo.active_dataset_version() == VERSION


def test_foreign_keys_are_enforced_on_every_connection(db_path: Path) -> None:
    with connection(db_path) as conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO v2_hospital_capability (hospital_id, capability_code, status) "
                "VALUES ('SYN-H-A', 'not_in_catalog', 'documented')"
            )


def test_missing_database_raises_not_ready(tmp_path: Path) -> None:
    with pytest.raises(DatabaseNotReady):
        SqliteHospitalRepository(tmp_path / "absent.db").get("SYN-H-A")
