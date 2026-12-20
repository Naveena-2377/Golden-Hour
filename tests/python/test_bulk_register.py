"""Register checks for data/statewide/raw/bulk/register.json.

The bulk downloads and register are git-ignored local data. When the register is absent (fresh clone),
the tests skip with a reason instead of failing. No network access; hashes are recomputed from local files.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BULK = ROOT / "data" / "statewide" / "raw" / "bulk"
REGISTER = BULK / "register.json"
ALLOWED_LICENCE = {
    "open_licence_verified",
    "attribution_share_alike",
    "permission_required_unresolved",
    "not_permitted",
}
REQUIRED_ENTRY_FIELDS = {
    "id", "source_name", "url", "publisher", "retrieved_date", "download_status",
    "files", "licence_status", "licence_text", "attribution",
}
REQUIRED_FILE_FIELDS = {"local_path", "role", "sha256", "bytes"}


@pytest.fixture(scope="module")
def register() -> dict:
    if not REGISTER.exists():
        pytest.skip(f"bulk register absent (local, git-ignored): {REGISTER.relative_to(ROOT)}")
    return json.loads(REGISTER.read_text(encoding="utf-8"))


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def test_register_parses_and_has_entries(register: dict) -> None:
    assert isinstance(register.get("entries"), list)
    assert register["entries"], "register has no entries"
    ids = [e.get("id") for e in register["entries"]]
    assert len(ids) == len(set(ids)), "duplicate entry ids"


def test_every_entry_has_required_fields_and_licence_status(register: dict) -> None:
    for entry in register["entries"]:
        missing = REQUIRED_ENTRY_FIELDS - set(entry)
        assert not missing, f"{entry.get('id')}: missing fields {sorted(missing)}"
        assert entry["licence_status"] in ALLOWED_LICENCE, (
            f"{entry['id']}: bad licence_status {entry['licence_status']!r}"
        )
        assert entry["licence_text"].strip(), f"{entry['id']}: empty licence_text"
        assert entry["attribution"].strip(), f"{entry['id']}: empty attribution"


def test_failed_entries_record_a_reason(register: dict) -> None:
    for entry in register["entries"]:
        if entry["download_status"] == "failed":
            assert entry.get("failure_reason"), f"{entry['id']}: failed without failure_reason"
            assert entry["files"] == [], f"{entry['id']}: failed entry lists files"
        else:
            assert entry["download_status"] == "downloaded", entry["id"]
            assert entry["files"], f"{entry['id']}: downloaded entry lists no files"


def test_each_local_path_exists_and_sha256_matches(register: dict) -> None:
    checked = 0
    for entry in register["entries"]:
        for f in entry["files"]:
            missing = REQUIRED_FILE_FIELDS - set(f)
            assert not missing, f"{entry['id']}: file missing fields {sorted(missing)}"
            path = ROOT / f["local_path"]
            assert path.is_file(), f"{entry['id']}: missing local file {f['local_path']}"
            assert path.stat().st_size == f["bytes"], f"{entry['id']}: byte count mismatch {f['local_path']}"
            assert _sha256(path) == f["sha256"], f"{entry['id']}: sha256 mismatch {f['local_path']}"
            checked += 1
    assert checked > 0, "no local files were checked"


def test_bulk_dir_is_git_ignored() -> None:
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "data/statewide/raw/bulk/" in [line.strip() for line in gitignore]
