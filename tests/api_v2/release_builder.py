"""Build schema-valid synthetic dataset releases for the importer tests. Test helper, owner: M2.

The input is contracts/v2/fixtures/scenarios.synthetic.json (scenarios A to H). That file uses the older
mock wire shape, so each scenario hospital is expanded here into a full dataset.schema.json record.
Every value is synthetic. No statewide data is read.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
SCENARIOS_PATH = REPO_ROOT / "contracts" / "v2" / "fixtures" / "scenarios.synthetic.json"
RELEASE_JSON = "tamil_nadu_hospitals.json"
MANIFEST_JSON = "manifest.json"
SOURCE_ID = "SRC-SYN"
GENERATED_AT = "2026-12-19T10:00:00Z"

Record = dict[str, Any]


def _schedule(src: Record | None) -> Record | None:
    if src is None:
        return None
    hours = [
        {
            "weekday": iv["weekday"],
            "opens_at": iv["opens_at"],
            "closes_at": iv["closes_at"],
            "end_day_offset": 1 if iv["closes_at"] < iv["opens_at"] else 0,
        }
        for iv in src["weekly_hours"]
    ]
    return {
        "timezone": "Asia/Kolkata",
        "always_open": src["always_open"],
        "weekly_hours": hours,
        "evidence_ids": list(src["evidence_ids"]),
        "last_verified_at": None,
    }


def _capability(src: Record) -> Record:
    return {
        "capability_code": src["capability_code"],
        "status": src["status"],
        "quantity": src["quantity"],
        "schedule": _schedule(src["schedule"]),
        "coverage_type": None,
        "evidence_ids": list(src["evidence_ids"]),
        "last_verified_at": None,
    }


def _hospital(src: Record) -> Record:
    coords = copy.deepcopy(src["coordinates"])
    return {
        "hospital_id": src["hospital_id"],
        "name": copy.deepcopy(src["name"]),
        "alternate_names": [],
        "external_ids": [],
        "state": "Tamil Nadu",
        "district": src["district"],
        "district_code": None,
        "taluk": None,
        "city": None,
        "locality": None,
        "address": src["address"],
        "pincode": None,
        "coordinates": coords,
        "entrance_coordinates": None,
        "coordinate_source": "synthetic" if coords else None,
        "coordinates_verified": src["coordinates_verified"],
        "entrance_coordinates_verified": False,
        "coordinate_accuracy_m": None,
        "ownership": src["ownership"],
        "facility_type": "hospital",
        "facility_type_raw": None,
        "speciality_type": "unknown",
        "system_of_medicine": "unknown",
        "system_of_medicine_raw": None,
        "registration_status": "unknown",
        "registration_applied_date": None,
        "operational_status": "unknown",
        "contacts": [],
        "emergency_phone": src["emergency_phone"],
        "phone_verified": src["phone_verified"],
        "total_beds": None,
        "icu_beds_total": None,
        "nicu_beds_total": None,
        "picu_beds_total": None,
        "operation_theatre_count": None,
        "hospital_schedule": None,
        "capabilities": [_capability(c) for c in src["capabilities"]],
        "scheme_specialties": [],
        "designations": [
            {
                "scheme": d["scheme"],
                "level": d["level"],
                "status": "listed",
                "grade": None,
                "tpa": None,
                "directorate": None,
                "edc_raw": None,
                "edc_date_raw": None,
                "source_year": None,
                "evidence_ids": list(d["evidence_ids"]),
            }
            for d in src["designations"]
        ],
        "associated_blood_centre_ids": [],
        "availability": [],
        "evidence_ids": list(src["evidence_ids"]),
        "field_evidence": [],
        "identity_match_status": "resolved",
        "conflicting_fields": [],
        "missing_fields": [],
        "last_verified_at": None,
        "synthetic": True,
    }


def synthetic_release(dataset_version: str = "statewide-001") -> Record:
    """A full dataset.schema.json document with scenarios A to H (all synthetic, demo true)."""
    scenarios = json.loads(SCENARIOS_PATH.read_text(encoding="utf-8"))
    evidence = [
        {
            "evidence_id": e["evidence_id"],
            "source_id": SOURCE_ID,
            "source_record_id": None,
            "source_row_number": 1,
            "source_page_number": None,
            "source_field": "capabilities",
            "claim": f"SYNTHETIC claim {e['evidence_id']}",
            "source_data_date": None,
            "retrieved_at": e["retrieved_at"],
            "verified_at": e["verified_at"],
            "verification": e["verification"],
            "notes": None,
        }
        for e in scenarios["evidence"]
    ]
    return {
        "schema_version": "2.0.0",
        "dataset_version": dataset_version,
        "generated_at": GENERATED_AT,
        "source_cutoff": None,
        "state": "Tamil Nadu",
        "demo": True,
        "synthetic": True,
        "sources": [
            {
                "source_id": SOURCE_ID,
                "source_name": "SYNTHETIC source registry",
                "filename": "synthetic_registry.csv",
                "source_url": None,
                "sha256": hashlib.sha256(b"synthetic registry").hexdigest(),
                "source_data_date": None,
                "source_data_period": None,
                "retrieved_at": GENERATED_AT,
                "access_terms": "synthetic test data",
                "source_kind": "other",
            }
        ],
        "evidence": evidence,
        "capability_catalog": [
            {
                "capability_code": "emergency_department",
                "label": "Emergency department",
                "category": "emergency",
                "unit": None,
                "description": "SYNTHETIC catalog entry",
            },
            {
                "capability_code": "ct",
                "label": "CT scanner",
                "category": "equipment",
                "unit": "scanner",
                "description": "SYNTHETIC catalog entry",
            },
        ],
        "hospitals": [_hospital(s["hospital"]) for s in scenarios["scenarios"]],
        "blood_centres": [],
        "identity_review": [],
    }


def manifest_for(doc: Record, release_bytes: bytes) -> Record:
    """Release manifest in the data contract section 7 shape, as scripts/v2 writes it."""
    return {
        "dataset_version": doc["dataset_version"],
        "schema_version": doc["schema_version"],
        "generated_at": doc["generated_at"],
        "source_cutoff": doc["source_cutoff"],
        "demo": doc["demo"],
        "synthetic": doc["synthetic"],
        "counts": {"hospitals": len(doc["hospitals"]), "blood_centres": len(doc["blood_centres"])},
        "assets": [
            {
                "name": RELEASE_JSON,
                "role": "json",
                "bytes": len(release_bytes),
                "sha256": hashlib.sha256(release_bytes).hexdigest(),
            }
        ],
    }


def write_release(directory: Path, doc: Record, manifest_overrides: Record | None = None) -> Path:
    """Write tamil_nadu_hospitals.json and a manifest.json that lists it with its real hash."""
    directory.mkdir(parents=True, exist_ok=True)
    release_bytes = json.dumps(doc, indent=2, sort_keys=True).encode("utf-8")
    (directory / RELEASE_JSON).write_bytes(release_bytes)
    manifest = manifest_for(doc, release_bytes)
    manifest.update(manifest_overrides or {})
    (directory / MANIFEST_JSON).write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    return directory
