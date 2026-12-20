"""Build the statewide-001 statewide hospital release (data contract sections 5-7).

Usage (from the repository root):

    .venv/Scripts/python.exe -I scripts/v2/build_statewide_release.py
    .venv/Scripts/python.exe -I scripts/v2/build_statewide_release.py --generated-at 2026-12-19T00:00:00Z

Outputs go to data/statewide/releases/statewide-001/. The output is deterministic: sorted records, a fixed
generated_at (default 2026-12-19T00:00:00Z), and no wall-clock values. Rerunning with the same
inputs and arguments produces byte-identical files. The build fails, and writes nothing into the
release directory beyond the stage it reached, if any validation check fails.

Not clinical approval. No clinical review is recorded in this output.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from data_v2.csv_sources import RAW_DIR
from data_v2.release import (
    DATASET_VERSION,
    DEFAULT_GENERATED_AT,
    RELEASE_DIR,
    build_release,
    write_release,
)


def _generated_at(text: str) -> str:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", text):
        raise argparse.ArgumentTypeError("expected UTC timestamp like 2026-12-19T00:00:00Z")
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--generated-at", type=_generated_at, default=DEFAULT_GENERATED_AT,
                        help="UTC generated_at written into every asset (default %(default)s)")
    parser.add_argument("--raw-dir", type=Path, default=RAW_DIR, help="raw input directory")
    parser.add_argument("--out-dir", type=Path, default=RELEASE_DIR,
                        help="release directory (default data/statewide/releases/statewide-001)")
    args = parser.parse_args(argv)

    data = build_release(args.raw_dir, args.generated_at)
    manifest = write_release(data, args.out_dir)
    counts = manifest["counts"]
    print(f"release {DATASET_VERSION} written to {args.out_dir}")
    print(json.dumps(counts, indent=1, sort_keys=True))
    for asset in manifest["assets"]:
        print(f"{asset['bytes']:>12}  {asset['sha256']}  {asset['name']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
