"""Register checks for data/statewide/enriched/evidence_sources.json.

The register and the files it points to are git-ignored local data. When the register is absent (fresh clone),
the tests skip with a reason instead of failing. No network access; hashes are recomputed from local files.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
REGISTER = ROOT / "data" / "statewide" / "enriched" / "evidence_sources.json"
ALLOWED_LICENCE = {"open_licence_verified", "permission_required_unresolved", "not_permitted"}
REQUIRED_FIELDS = {
    "id", "title", "publisher", "origin", "url", "retrieved_on", "local_path", "sha256",
    "bytes", "pages", "text_extractable", "licence_status", "attribution_text", "notes",
}


@pytest.fixture(scope="module")
def register() -> dict:
    if not REGISTER.exists():
        pytest.skip(f"evidence register not present: {REGISTER.relative_to(ROOT)}")
    return json.loads(REGISTER.read_text(encoding="utf-8"))


def test_register_parses_with_sources(register: dict) -> None:
    assert isinstance(register.get("sources"), list)
    assert register["sources"], "register has no sources"
    ids = [s["id"] for s in register["sources"]]
    assert len(ids) == len(set(ids)), "duplicate source ids"


def test_every_entry_has_required_fields(register: dict) -> None:
    for s in register["sources"]:
        missing = REQUIRED_FIELDS - set(s)
        assert not missing, f"{s.get('id')} missing {sorted(missing)}"


def test_every_local_path_exists(register: dict) -> None:
    for s in register["sources"]:
        path = ROOT / s["local_path"]
        assert path.is_file(), f"{s['id']}: missing {s['local_path']}"


def test_every_sha256_matches_file(register: dict) -> None:
    for s in register["sources"]:
        path = ROOT / s["local_path"]
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest == s["sha256"], f"{s['id']}: sha256 mismatch"
        assert path.stat().st_size == s["bytes"], f"{s['id']}: byte size mismatch"


def test_no_entry_lacks_licence_status(register: dict) -> None:
    for s in register["sources"]:
        status = s.get("licence_status")
        assert status, f"{s['id']}: licence_status missing"
        assert status in ALLOWED_LICENCE, f"{s['id']}: unknown licence_status {status!r}"
