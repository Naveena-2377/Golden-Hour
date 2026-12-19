"""Import one Golden Hour 2.0 dataset release into the active SQLite database. Owner: M2.

Usage (from the repository root):

    .venv/Scripts/python.exe -I scripts/v2/import_release.py --release-dir <dir> --db-path <file.db>

Prints one JSON object on stdout. Exit codes:
- 0: activated, or unchanged (the same dataset_version and content is already active)
- 1: rejected (verification or validation failed) or the import failed. The active database is untouched.

Labelled prototype. Importing a release does not approve its clinical content.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from api.v2.importer import MAX_REPORTED_ERRORS, ImportFailed, ReleaseRejected, import_release


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Verify, validate and activate one v2 dataset release.")
    parser.add_argument("--release-dir", required=True, type=Path, help="directory with manifest.json")
    parser.add_argument("--db-path", required=True, type=Path, help="active SQLite database file")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        result = import_release(args.release_dir, args.db_path)
    except ReleaseRejected as exc:
        payload = {
            "status": "rejected",
            "error_count": len(exc.errors),
            "errors": exc.errors[:MAX_REPORTED_ERRORS],
        }
        print(json.dumps(payload, sort_keys=True))
        return 1
    except ImportFailed as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}, sort_keys=True))
        return 1
    payload = {
        "status": result.status,
        "dataset_version": result.dataset_version,
        "content_sha256": result.content_sha256,
        "counts": result.counts,
        "db_path": str(result.db_path),
        "db_sha256": result.db_sha256,
    }
    print(json.dumps(payload, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
