"""Build the statewide road-time grid (MOCK RULE, NOT CLINICAL) from the local release and OSRM.

Usage (from the repository root):

    .venv/Scripts/python.exe -I scripts/v2/build_statewide_gap.py
    .venv/Scripts/python.exe -I scripts/v2/build_statewide_gap.py --spacing-deg 0.1 \
        --boundary data/raw/<authoritative-state-boundary>.geojson

Inputs: data/statewide/releases/demo-001/tamil_nadu_hospitals.db (read-only), OSRM at OSRM_URL
(environment or .env; default http://127.0.0.1:5000). Output goes to data/out/gaps/statewide/
(git-ignored). Only OSRM_URL is read from .env; no other value is printed.

The run stops with a non-zero exit and writes nothing if OSRM is unreachable or returns an
unusable response. There is no straight-line fallback.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from pipeline._common import RoutingError  # noqa: E402
from pipeline.statewide_gap import DEFAULT_SPACING_DEG, run_statewide_gap  # noqa: E402

DEFAULT_RELEASE_DB = REPO_ROOT / "data/statewide/releases/demo-001/tamil_nadu_hospitals.db"
DEFAULT_OUT_DIR = REPO_ROOT / "data/out/gaps/statewide"
DEFAULT_OSRM_URL = "http://127.0.0.1:5000"
OSM_PROVENANCE = REPO_ROOT / "data/raw/osm/provenance.json"


def read_osrm_url() -> str:
    value = os.environ.get("OSRM_URL", "").strip()
    env_path = REPO_ROOT / ".env"
    if not value and env_path.is_file():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            key, _, val = line.partition("=")
            if key.strip() == "OSRM_URL" and val.strip():
                value = val.strip().strip('"').strip("'")
                break
    return value or DEFAULT_OSRM_URL


def osm_snapshot_date() -> str | None:
    try:
        data = json.loads(OSM_PROVENANCE.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    value = data.get("dataset_snapshot_date")
    return value if isinstance(value, str) else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--release-db", type=Path, default=DEFAULT_RELEASE_DB)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--osrm-url", default=None, help="default: OSRM_URL from env or .env")
    parser.add_argument("--spacing-deg", type=float, default=DEFAULT_SPACING_DEG)
    parser.add_argument("--boundary", type=Path, default=None,
                        help="optional authoritative state boundary (GeoJSON Polygon/MultiPolygon)")
    args = parser.parse_args(argv)

    osrm_url = args.osrm_url or read_osrm_url()
    out_dir = args.out_dir if args.out_dir.is_absolute() else REPO_ROOT / args.out_dir
    try:
        result = run_statewide_gap(
            args.release_db,
            out_dir,
            osrm_url=osrm_url,
            spacing_deg=args.spacing_deg,
            boundary_path=args.boundary,
            osm_snapshot_date=osm_snapshot_date(),
        )
    except RoutingError as exc:
        print(f"statewide gap not built: {exc}", file=sys.stderr)
        return 2
    print("MOCK RULE, NOT CLINICAL")
    print(json.dumps(result["summary"], indent=2))
    print(f"wrote {result['paths']['geojson']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
