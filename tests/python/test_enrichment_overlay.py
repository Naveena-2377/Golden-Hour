"""Tests for the enrichment overlay loader. Synthetic fixtures only, written to a temp directory."""

from __future__ import annotations

import csv
import importlib.util
import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def overlay():
    spec = importlib.util.spec_from_file_location(
        "load_enrichment_overlay", ROOT / "scripts" / "v2" / "load_enrichment_overlay.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _write(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


@pytest.fixture()
def enriched_dir(tmp_path: Path) -> Path:
    d = tmp_path / "enriched"
    d.mkdir()
    _write(
        d / "Tamil_Nadu_Trauma_Care_Hospitals_Enriched.csv",
        [
            {
                "hospital_id": "T-001",
                "ct_centre_2021_22": "documented_directory_2021_22",
                "mri_centre_2021_22": "not_listed_in_source",
                "ct_128_slice_2021_22": "not_listed_in_source",
                "directory_phone_2021_22": "0000-000001",
                "operational_status": "unknown",
                "emergency_phone": "",
            },
            {
                "hospital_id": "T-002",
                "ct_centre_2021_22": "",
                "mri_centre_2021_22": "",
                "ct_128_slice_2021_22": "",
                "directory_phone_2021_22": "",
                "operational_status": "",
                "emergency_phone": "",
            },
        ],
    )
    _write(
        d / "Capability_Evidence.csv",
        [
            {
                "hospital_id": "T-001",
                "field": "ct_scanner_centre",
                "value": "listed",
                "status": "documented_directory",
                "source_id": "TNMSC_AR_2021_22_CT",
                "source_period": "2021-22",
                "page": "p.33",
                "note": "synthetic",
            },
        ],
    )
    _write(
        d / "Hospital_Identity_Review.csv",
        [
            {
                "source_id": "TNMSC_AR_2021_22_CT",
                "source_row": "1",
                "source_name": "Synthetic Hospital",
                "source_place": "Alpha",
                "decision": "matched_unambiguous",
                "candidate_hospital_id": "T-001",
                "candidate_ids_considered": "T-001",
                "top_candidate_name": "Synthetic Hospital",
                "top_score": "1.00",
                "merge_performed": "no",
            },
        ],
    )
    _write(
        d / "Source_Registry.csv",
        [
            {
                "source_id": "TNMSC_AR_2021_22_CT",
                "file": "synthetic.pdf",
                "sha256": "0" * 64,
                "bytes": "10",
                "licence_status": "permission_unresolved_local_only",
                "use_in_this_run": "extracted",
            },
        ],
    )
    return d


def test_overlay_counts_match_inputs(overlay, enriched_dir, tmp_path):
    counts = overlay.build_overlay(enriched_dir, tmp_path / "overlay.sqlite")
    assert counts == {
        "hospital_enrichment": 2,
        "capability_evidence": 1,
        "identity_review": 1,
        "source_registry": 1,
    }


def test_missing_values_stay_explicit_not_absent(overlay, enriched_dir, tmp_path):
    db = tmp_path / "overlay.sqlite"
    overlay.build_overlay(enriched_dir, db)
    con = sqlite3.connect(db)
    try:
        row = con.execute(
            "SELECT ct_centre_2021_22, operational_status FROM hospital_enrichment WHERE hospital_id = 'T-002'"
        ).fetchone()
    finally:
        con.close()
    # A blank source value becomes the explicit source status, never a claim of absence or operation.
    assert row == ("not_listed_in_source", "unknown")


def test_rebuild_replaces_previous_overlay(overlay, enriched_dir, tmp_path):
    db = tmp_path / "overlay.sqlite"
    overlay.build_overlay(enriched_dir, db)
    counts = overlay.build_overlay(enriched_dir, db)
    assert counts["hospital_enrichment"] == 2
