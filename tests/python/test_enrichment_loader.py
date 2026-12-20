"""Tests for api/v2/enrichment.py, the read-only overlay loader. Synthetic data only, in tmp_path.

The overlay is built with the real producer, scripts/v2/load_enrichment_overlay.py, so the schema under test is
the one the producer writes.
"""

from __future__ import annotations

import csv
import importlib.util
import os
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api.v2 import enrichment  # noqa: E402
from api.v2.enrichment import (  # noqa: E402
    BASE_FIELDS,
    load_overlay,
    overlay_for_path,
)


@pytest.fixture(scope="module")
def producer():
    spec = importlib.util.spec_from_file_location(
        "load_enrichment_overlay", ROOT / "scripts" / "v2" / "load_enrichment_overlay.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _write(path: Path, rows: list[dict[str, str]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


ENRICHED_FIELDS = [
    "hospital_id", "nk48_source_row", "ct_centre_2021_22", "mri_centre_2021_22", "ct_128_slice_2021_22",
    "directory_phone_2021_22", "operational_status", "emergency_phone",
]
EVIDENCE_FIELDS = ["hospital_id", "field", "value", "status", "source_id", "source_period", "page", "note"]
REVIEW_FIELDS = [
    "source_id", "source_row", "source_name", "decision", "candidate_hospital_id",
    "candidate_ids_considered", "top_score", "merge_performed",
]
SOURCE_FIELDS = ["source_id", "file", "sha256", "bytes", "licence_status", "use_in_this_run"]


def _release_db(path: Path, version: str = "statewide-001") -> Path:
    """Minimal release stand-in: the two tables the producer reads. R-4 maps to two hospitals, so it is not linked."""
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE v2_dataset_release (dataset_version TEXT)")
    con.execute("INSERT INTO v2_dataset_release VALUES (?)", (version,))
    con.execute("CREATE TABLE v2_external_id (hospital_id TEXT, namespace TEXT, value TEXT)")
    con.executemany(
        "INSERT INTO v2_external_id VALUES (?, 'nk48_row_id', ?)",
        [("R-1", "1"), ("R-2", "2"), ("R-3", "3"), ("R-4a", "4"), ("R-4b", "4")],
    )
    con.commit()
    con.close()
    return path


def _review(source: str, row: str, decision: str, candidate: str) -> dict[str, str]:
    return {
        "source_id": source, "source_row": row, "source_name": f"Synthetic {row}", "decision": decision,
        "candidate_hospital_id": candidate, "candidate_ids_considered": candidate, "top_score": "1.00",
        "merge_performed": "no",
    }


def _evidence(hospital: str, field: str, value: str, status: str, source: str, period: str = "2021-22") -> dict:
    return {
        "hospital_id": hospital, "field": field, "value": value, "status": status, "source_id": source,
        "source_period": period, "page": "p.1", "note": "synthetic",
    }


@pytest.fixture()
def built_overlay(producer, tmp_path: Path) -> Path:
    """Synthetic overlay. Overlay T-n links to release R-n. T-1 is attached. T-2 has only ambiguous evidence.
    T-3 has conflicting values. T-4 links to nothing, so its matched evidence is still review-only."""
    enriched = tmp_path / "enriched"
    enriched.mkdir()
    _write(
        enriched / "Tamil_Nadu_Trauma_Care_Hospitals_Enriched.csv",
        [{k: "" for k in ENRICHED_FIELDS} | {"hospital_id": f"T-{n}", "nk48_source_row": str(n)} for n in (1, 2, 3, 4)],
        ENRICHED_FIELDS,
    )
    _write(
        enriched / "Capability_Evidence.csv",
        [
            _evidence("T-1", "ct_scanner_centre", "listed", "documented_directory", "SRC_A"),
            _evidence("T-1", "directory_phone", "0000-000001", "documented_directory", "SRC_A"),
            # Same source row would attach only if identity matched. Here T-2 is ambiguous in SRC_B.
            _evidence("T-2", "mri_centre", "listed", "documented_directory", "SRC_B"),
            # Undocumented status never becomes a fact.
            _evidence("T-1", "mri_centre", "listed", "unverified_note", "SRC_A"),
            # Two matched sources disagree.
            _evidence("T-3", "ct_128_slice_centre", "listed", "documented_directory", "SRC_A"),
            _evidence("T-3", "ct_128_slice_centre", "not listed", "historical_documented", "SRC_C", "2019-20"),
            # T-4 is matched but has no release link, so nothing attaches.
            _evidence("T-4", "mri_centre", "listed", "documented_directory", "SRC_A"),
        ],
        EVIDENCE_FIELDS,
    )
    _write(
        enriched / "Hospital_Identity_Review.csv",
        [
            _review("SRC_A", "1", "matched_unambiguous", "T-1"),
            _review("SRC_A", "2", "matched_unambiguous", "T-3"),
            _review("SRC_B", "1", "ambiguous_review", ""),
            _review("SRC_B", "2", "unmatched", ""),
            _review("SRC_C", "1", "matched_unambiguous", "T-3"),
            _review("SRC_A", "3", "matched_unambiguous", "T-4"),
        ],
        REVIEW_FIELDS,
    )
    _write(
        enriched / "Source_Registry.csv",
        [
            {"source_id": s, "file": "synthetic.pdf", "sha256": "0" * 64, "bytes": "10",
             "licence_status": "permission_unresolved_local_only", "use_in_this_run": "extracted"}
            for s in ("SRC_A", "SRC_B", "SRC_C")
        ],
        SOURCE_FIELDS,
    )
    db = tmp_path / "out" / "overlay.sqlite"
    producer.build_overlay(enriched, db, release_db=_release_db(tmp_path / "release.db"))
    return db


def test_empty_or_missing_path_is_not_configured(tmp_path):
    assert load_overlay(None).state == "not_configured"
    assert load_overlay("").state == "not_configured"
    assert load_overlay("   ").state == "not_configured"
    missing = tmp_path / "absent.sqlite"
    index = load_overlay(missing)
    assert index.state == "not_configured"
    assert index.attached == {}
    assert not missing.exists(), "the loader must not create a file"


def test_non_database_file_is_unavailable_not_a_crash(tmp_path):
    bogus = tmp_path / "bogus.sqlite"
    bogus.write_bytes(b"this is not a sqlite database at all" * 10)
    index = load_overlay(bogus)
    assert index.state == "unavailable"
    assert index.attached == {}


def test_database_without_overlay_tables_is_unavailable(tmp_path):
    db = tmp_path / "other.sqlite"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE unrelated (x INTEGER)")
    con.commit()
    con.close()
    assert load_overlay(db).state == "unavailable"


def test_only_matched_documented_rows_are_attached(built_overlay):
    index = load_overlay(built_overlay)
    assert index.state == "configured"
    assert index.is_attached("R-1")
    t1 = {f.field: f for f in index.fields_for("R-1")}
    assert t1["ct_scanner_centre"].value == "listed"
    assert t1["ct_scanner_centre"].evidence_status == "documented_in_source"
    assert t1["ct_scanner_centre"].source_ids == ("SRC_A",)
    assert t1["ct_scanner_centre"].source_date == "2021-22"
    # The undocumented 'unverified_note' row for mri_centre must not become a fact.
    assert t1["mri_centre"].evidence_status == "unknown"
    assert t1["mri_centre"].value is None


def test_ambiguous_and_unmatched_rows_are_never_attached(built_overlay):
    index = load_overlay(built_overlay)
    assert not index.is_attached("R-2")
    assert "R-2" not in index.attached
    for f in index.fields_for("R-2"):
        assert f.evidence_status == "unknown"
        assert f.value is None


def test_review_counts_are_internal_and_not_facts(built_overlay):
    index = load_overlay(built_overlay)
    assert index.review_counts["ambiguous_review"] == 1
    assert index.review_counts["unmatched"] == 1
    assert index.review_counts["matched_unambiguous"] == 4
    assert index.review_counts["evidence_rows_attached"] == 4  # T-1 x2, T-3 x2
    # T-2 ambiguous, T-1 undocumented, T-4 unlinked
    assert index.review_counts["evidence_rows_review_only"] == 3
    assert index.review_counts["identity_matches_without_release_link"] == 1


def test_conflicting_values_are_not_rendered_as_a_value(built_overlay):
    index = load_overlay(built_overlay)
    field = next(f for f in index.fields_for("R-3") if f.field == "ct_128_slice_centre")
    assert field.evidence_status == "conflicting"
    assert field.value is None
    assert field.source_ids == ("SRC_A", "SRC_C")


def test_unlinked_hospital_is_never_attached(built_overlay):
    index = load_overlay(built_overlay)
    assert not index.is_attached("R-4")
    assert index.release_dataset_version == "statewide-001"


def test_unknown_is_a_value_for_every_base_field(built_overlay):
    index = load_overlay(built_overlay)
    for hospital in ("R-1", "R-4", "NOT-IN-OVERLAY"):
        fields = index.fields_for(hospital)
        names = [f.field for f in fields]
        assert names[: len(BASE_FIELDS)] == list(BASE_FIELDS)
        for f in fields:
            if f.evidence_status == "unknown":
                assert f.value is None
                assert f.source_ids == ()


def test_every_field_is_marked_redistribution_unresolved(built_overlay):
    index = load_overlay(built_overlay)
    for hospital in ("R-1", "R-3", "R-4"):
        for f in index.fields_for(hospital):
            assert f.redistribution == "unresolved"
            assert f.as_dict()["redistribution"] == "unresolved"


def test_loader_is_read_only(built_overlay):
    before = (built_overlay.stat().st_mtime_ns, built_overlay.stat().st_size)
    load_overlay(built_overlay)
    overlay_for_path(built_overlay)
    after = (built_overlay.stat().st_mtime_ns, built_overlay.stat().st_size)
    assert before == after
    assert not built_overlay.with_name(built_overlay.name + "-journal").exists()
    with pytest.raises(sqlite3.OperationalError):
        con = sqlite3.connect(f"{built_overlay.resolve().as_uri()}?mode=ro", uri=True)
        try:
            con.execute("DELETE FROM capability_evidence")
        finally:
            con.close()


def test_overlay_for_path_rereads_when_file_changes(built_overlay):
    first = overlay_for_path(built_overlay)
    assert overlay_for_path(built_overlay) is first  # cached while unchanged
    con = sqlite3.connect(built_overlay)
    con.execute("DELETE FROM capability_evidence")
    con.commit()
    con.close()
    st = built_overlay.stat()
    os.utime(built_overlay, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    second = overlay_for_path(built_overlay)
    assert second is not first
    assert second.attached_hospital_count == 0


def test_cache_is_not_used_for_missing_file(tmp_path):
    assert overlay_for_path(tmp_path / "nope.sqlite").state == "not_configured"
    assert enrichment.OverlayIndex(state="configured").attached_hospital_count == 0


def test_overlay_built_without_release_link_is_unavailable(producer, tmp_path, built_overlay):
    enriched = tmp_path / "enriched"
    unlinked = tmp_path / "unlinked.sqlite"
    producer.build_overlay(enriched, unlinked)  # no release_db: release_link stays empty
    index = load_overlay(unlinked)
    assert index.state == "unavailable"
    assert index.attached == {}


def test_overlay_is_usable_only_for_the_release_it_was_linked_against(built_overlay):
    index = load_overlay(built_overlay)
    assert index.usable_for("statewide-001") is True
    assert index.usable_for("demo-002") is False
    assert enrichment.OverlayIndex(state="not_configured").usable_for("statewide-001") is False
