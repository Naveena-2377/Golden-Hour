"""Tests for api/v2/importer.py and scripts/v2/import_release.py. Synthetic releases only (see release_builder).

The statewide release test runs only when data/statewide/releases/statewide-001/tamil_nadu_hospitals.json exists.
"""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from release_builder import RELEASE_JSON, synthetic_release, write_release

from api.v2 import importer
from api.v2.database import connection
from api.v2.importer import ReleaseRejected, import_release
from api.v2.repository import SqliteHospitalRepository
from core_v2.errors import DatasetVersionMismatch

REPO_ROOT = Path(__file__).resolve().parents[2]
CLI = REPO_ROOT / "scripts" / "v2" / "import_release.py"
STATEWIDE_RELEASE = REPO_ROOT / "data" / "statewide" / "releases" / "statewide-001"
SCENARIO_IDS = [f"SYN-H-{letter}" for letter in "ABCDEFGH"]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _hospital(doc: dict, hospital_id: str) -> dict:
    return next(h for h in doc["hospitals"] if h["hospital_id"] == hospital_id)


def _capability(hospital: dict, code: str) -> dict:
    return next(c for c in hospital["capabilities"] if c["capability_code"] == code)


@pytest.fixture()
def paths(tmp_path: Path) -> dict[str, Path]:
    active_dir = tmp_path / "active"
    return {
        "db": active_dir / "tamil_nadu_hospitals.db",
        "active_dir": active_dir,
        "root": tmp_path,
    }


@pytest.fixture()
def active_db(paths: dict[str, Path]) -> Path:
    """Import statewide-001 as the active release."""
    release = write_release(paths["root"] / "release-statewide-001", synthetic_release("statewide-001"))
    result = import_release(release, paths["db"])
    assert result.status == "activated"
    return paths["db"]


def _mutate(mutator: Callable[[dict], None], name: str, paths: dict[str, Path], version: str = "demo-002") -> Path:
    doc = synthetic_release(version)
    mutator(doc)
    return write_release(paths["root"] / name, doc)


def test_valid_release_imports_and_every_hospital_is_retrievable(paths: dict[str, Path]) -> None:
    doc = synthetic_release("statewide-001")
    release = write_release(paths["root"] / "release", doc)

    result = import_release(release, paths["db"])

    assert result.status == "activated"
    assert result.dataset_version == "statewide-001"
    assert result.counts["hospitals"] == 8
    assert result.counts["spatial_points"] == 7  # SYN-H-F has no coordinates and is not indexed
    assert result.db_sha256 == _sha(paths["db"])
    repo = SqliteHospitalRepository(paths["db"])
    for hospital_id in SCENARIO_IDS:
        assert repo.get(hospital_id)["hospital_id"] == hospital_id
    assert repo.get_manifest()["hospital_count"] == 8
    assert repo.active_dataset_version() == "statewide-001"
    ids = [h["hospital_id"] for h in repo.search({"lat": 13.0, "lon": 80.2}, {"max_distance_m": 200_000})]
    assert "SYN-H-F" not in ids
    assert ids[0] == "SYN-H-A"
    with connection(paths["db"], readonly=True) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_same_version_same_content_is_idempotent(paths: dict[str, Path], active_db: Path) -> None:
    before = _sha(active_db)
    result = import_release(paths["root"] / "release-statewide-001", active_db)
    assert result.status == "unchanged"
    assert _sha(active_db) == before


def test_same_version_different_content_is_rejected(paths: dict[str, Path], active_db: Path) -> None:
    def rename(doc: dict) -> None:
        doc["dataset_version"] = "statewide-001"
        _hospital(doc, "SYN-H-A")["name"]["en"] = "SYNTHETIC RENAMED"

    release = _mutate(rename, "renamed", paths, version="statewide-001")
    before = _sha(active_db)
    with pytest.raises(ReleaseRejected, match="already active with different content"):
        import_release(release, active_db)
    assert _sha(active_db) == before


def test_new_version_replaces_active_release(paths: dict[str, Path], active_db: Path) -> None:
    release = write_release(paths["root"] / "release-demo-002", synthetic_release("demo-002"))
    result = import_release(release, active_db)
    assert result.status == "activated"
    repo = SqliteHospitalRepository(active_db)
    assert repo.active_dataset_version() == "demo-002"
    with pytest.raises(DatasetVersionMismatch):
        repo.get("SYN-H-A", dataset_version="statewide-001")


def _mutation_cases() -> list[tuple[str, Callable[[dict], None], str]]:
    def ownership(doc: dict) -> None:
        _hospital(doc, "SYN-H-A")["ownership"] = "bogus"

    def opens_at(doc: dict) -> None:  # negative case from contracts/v2/fixtures/negative/cases.json
        _capability(_hospital(doc, "SYN-H-B"), "emergency_department")["schedule"]["weekly_hours"][0]["opens_at"] = "25:00"

    def bad_date(doc: dict) -> None:
        _hospital(doc, "SYN-H-A")["registration_applied_date"] = "2026-02-30"

    def dangling_evidence(doc: dict) -> None:
        _hospital(doc, "SYN-H-A")["evidence_ids"].append("EV-MISSING")

    def duplicate_hospital(doc: dict) -> None:
        doc["hospitals"].append(copy.deepcopy(doc["hospitals"][0]))

    def absent_without_evidence(doc: dict) -> None:
        _capability(_hospital(doc, "SYN-H-A"), "ct")["evidence_ids"] = []

    def unmatched_emergency_phone(doc: dict) -> None:
        _hospital(doc, "SYN-H-A")["emergency_phone"] = "04400000000"

    def dangling_review_candidate(doc: dict) -> None:
        doc["identity_review"].append({
            "review_id": "REV-1", "source_id": "SRC-SYN", "source_record_id": "row-1",
            "candidate_hospital_ids": ["SYN-H-NOPE"], "reason": "synthetic", "status": "pending",
        })

    def overnight_flag(doc: dict) -> None:
        _capability(_hospital(doc, "SYN-H-B"), "emergency_department")["schedule"]["weekly_hours"][0]["end_day_offset"] = 0

    def outside_india(doc: dict) -> None:
        _hospital(doc, "SYN-H-A")["coordinates"] = {"lat": 51.5, "lon": -0.1}

    def unknown_capability(doc: dict) -> None:
        _hospital(doc, "SYN-H-A")["capabilities"].append({
            "capability_code": "not_in_catalog", "status": "documented", "quantity": None, "schedule": None,
            "coverage_type": None, "evidence_ids": ["EV-SYN-001"], "last_verified_at": None,
        })

    def synthetic_not_demo(doc: dict) -> None:
        doc["demo"] = False

    return [
        ("schema_ownership_enum", ownership, "schema"),
        ("schema_schedule_time", opens_at, "schema"),
        ("schema_date_format", bad_date, "schema"),
        ("dangling_evidence", dangling_evidence, "unknown evidence id EV-MISSING"),
        ("duplicate_hospital_id", duplicate_hospital, "duplicate hospital id"),
        ("absent_without_evidence", absent_without_evidence, "requires evidence"),
        ("emergency_phone_unmatched", unmatched_emergency_phone, "emergency_phone has no matching phone contact"),
        ("dangling_review_candidate", dangling_review_candidate, "candidate SYN-H-NOPE is not a hospital"),
        ("overnight_flag_inconsistent", overnight_flag, "end_day_offset 0 is inconsistent"),
        ("coordinates_outside_india", outside_india, "outside the India plausibility box"),
        ("capability_not_in_catalog", unknown_capability, "not in the capability catalog"),
        ("synthetic_not_demo", synthetic_not_demo, "synthetic data must be labelled demo"),
    ]


@pytest.mark.parametrize(("name", "mutator", "expected"), _mutation_cases(), ids=[c[0] for c in _mutation_cases()])
def test_invalid_release_is_rejected_and_previous_release_still_served(
    name: str, mutator: Callable[[dict], None], expected: str, paths: dict[str, Path], active_db: Path,
) -> None:
    release = _mutate(mutator, name, paths)
    before = _sha(active_db)

    with pytest.raises(ReleaseRejected) as excinfo:
        import_release(release, active_db)

    assert any(expected in message for message in excinfo.value.errors), excinfo.value.errors
    assert _sha(active_db) == before
    assert not list(paths["active_dir"].glob(".*.tmp"))
    repo = SqliteHospitalRepository(active_db)
    assert repo.active_dataset_version() == "statewide-001"
    assert repo.get("SYN-H-A", dataset_version="statewide-001")["hospital_id"] == "SYN-H-A"


def test_manifest_demo_flag_mismatch_is_rejected(paths: dict[str, Path], active_db: Path) -> None:
    release = write_release(paths["root"] / "demo-mismatch", synthetic_release("demo-002"),
                            manifest_overrides={"demo": False})
    before = _sha(active_db)
    with pytest.raises(ReleaseRejected) as excinfo:
        import_release(release, active_db)
    assert any("demo flag mismatch" in m for m in excinfo.value.errors)
    assert _sha(active_db) == before


def test_manifest_hospital_count_mismatch_is_rejected(paths: dict[str, Path]) -> None:
    release = write_release(paths["root"] / "count", synthetic_release("statewide-001"),
                            manifest_overrides={"counts": {"hospitals": 9}})
    with pytest.raises(ReleaseRejected, match="hospital count mismatch"):
        import_release(release, paths["db"])
    assert not paths["db"].exists()


def test_hash_mismatch_is_rejected(paths: dict[str, Path], active_db: Path) -> None:
    release = write_release(paths["root"] / "tampered", synthetic_release("demo-002"))
    (release / RELEASE_JSON).write_bytes((release / RELEASE_JSON).read_bytes() + b"\n")
    with pytest.raises(ReleaseRejected, match="sha256 mismatch"):
        import_release(release, active_db)


def test_missing_listed_asset_is_rejected(paths: dict[str, Path]) -> None:
    release = write_release(paths["root"] / "missing", synthetic_release("statewide-001"))
    (release / RELEASE_JSON).unlink()
    with pytest.raises(ReleaseRejected, match="asset missing"):
        import_release(release, paths["db"])


def test_invalid_json_is_rejected(paths: dict[str, Path]) -> None:
    release = paths["root"] / "broken"
    release.mkdir(parents=True)
    (release / "manifest.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ReleaseRejected, match="manifest.json is not valid JSON"):
        import_release(release, paths["db"])


def test_failure_during_transaction_leaves_old_database_untouched(
    paths: dict[str, Path], active_db: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = _sha(active_db)
    release = write_release(paths["root"] / "release-demo-002", synthetic_release("demo-002"))
    original = importer._Writer._hospital
    calls = {"n": 0}

    def fail_mid_import(self, h: dict) -> None:
        calls["n"] += 1
        if calls["n"] == 3:
            raise RuntimeError("simulated failure mid-import")
        original(self, h)

    monkeypatch.setattr(importer._Writer, "_hospital", fail_mid_import)
    with pytest.raises(RuntimeError, match="simulated failure"):
        import_release(release, active_db)

    assert _sha(active_db) == before
    assert not list(paths["active_dir"].glob(".*.tmp"))
    assert SqliteHospitalRepository(active_db).active_dataset_version() == "statewide-001"


def test_failed_atomic_replace_leaves_old_database_untouched(
    paths: dict[str, Path], active_db: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = _sha(active_db)
    release = write_release(paths["root"] / "release-demo-002", synthetic_release("demo-002"))

    def refuse(src: str, dst: str) -> None:
        raise PermissionError("simulated lock on the active file")

    monkeypatch.setattr(importer.os, "replace", refuse)
    with pytest.raises(PermissionError):
        import_release(release, active_db)

    assert _sha(active_db) == before
    assert not list(paths["active_dir"].glob(".*.tmp"))


def test_cli_prints_json_and_exits_zero_on_success(paths: dict[str, Path]) -> None:
    release = write_release(paths["root"] / "cli-release", synthetic_release("statewide-001"))
    proc = subprocess.run(
        [sys.executable, str(CLI), "--release-dir", str(release), "--db-path", str(paths["db"])],
        capture_output=True, text=True, cwd=REPO_ROOT, check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["status"] == "activated"
    assert payload["dataset_version"] == "statewide-001"
    assert payload["counts"]["hospitals"] == 8
    assert payload["db_sha256"] == _sha(paths["db"])


def test_cli_exits_nonzero_on_rejection(paths: dict[str, Path]) -> None:
    release = _mutate(lambda doc: _hospital(doc, "SYN-H-A").__setitem__("ownership", "bogus"), "cli-bad", paths,
                      version="statewide-001")
    proc = subprocess.run(
        [sys.executable, str(CLI), "--release-dir", str(release), "--db-path", str(paths["db"])],
        capture_output=True, text=True, cwd=REPO_ROOT, check=False,
    )
    assert proc.returncode == 1
    payload = json.loads(proc.stdout)
    assert payload["status"] == "rejected"
    assert payload["errors"]
    assert not paths["db"].exists()


@pytest.mark.skipif(
    not (STATEWIDE_RELEASE / RELEASE_JSON).exists(),
    reason="statewide release data/statewide/releases/statewide-001 is not built in this checkout",
)
def test_real_statewide_release_imports_when_present(paths: dict[str, Path]) -> None:
    # The release database is a git-ignored build product. CI has no copy of it, so the test
    # skips there (the release build job rebuilds it separately).
    if not (STATEWIDE_RELEASE / "tamil_nadu_hospitals.db").exists():
        pytest.skip("release database not built in this checkout")
    result = import_release(STATEWIDE_RELEASE, paths["db"])
    manifest = json.loads((STATEWIDE_RELEASE / "manifest.json").read_text(encoding="utf-8"))
    assert result.status == "activated"
    assert result.counts["hospitals"] == manifest["counts"]["hospitals"]
