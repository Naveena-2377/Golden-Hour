"""Shared test setup. Keeps the developer's api/.env out of test runs.

api/__init__.py loads api/.env into os.environ when the api package is imported. Tests build their own
settings, so they must not inherit real-mode flags or keys from that file. Set before any test imports api.

Data guard: the live generated outputs (gap GeoJSON and served packs) must never be changed by a test run.
A test that writes there without a tmp output_dir is a bug; the session fails if any guarded file changes.
"""
import hashlib
import os
from pathlib import Path

import pytest

os.environ.setdefault("GOLDEN_HOUR_SKIP_DOTENV", "1")

ROOT = Path(__file__).resolve().parents[1]
GUARDED_DIRS = [ROOT / "data" / "out" / "gaps", ROOT / "data" / "out" / "packs"]


def _snapshot() -> dict[str, str]:
    seen: dict[str, str] = {}
    for base in GUARDED_DIRS:
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if path.is_file():
                seen[str(path.relative_to(ROOT))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return seen


def pytest_sessionstart(session):
    session.config._gh_data_guard = _snapshot()


def pytest_sessionfinish(session, exitstatus):
    before = getattr(session.config, "_gh_data_guard", None)
    if before is None:
        return
    after = _snapshot()
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    if changed:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
        print("\nDATA GUARD FAILED: tests changed generated outputs (must use tmp_path / output_dir):")
        for name in changed:
            print(f"  - {name}")
