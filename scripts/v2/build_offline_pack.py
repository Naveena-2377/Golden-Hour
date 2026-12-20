"""Build a v2 region offline pack from the statewide release with real OSRM times (WS5).

Usage (from the repo root):
  .venv/Scripts/python.exe scripts/v2/build_offline_pack.py --district Chennai
  .venv/Scripts/python.exe scripts/v2/build_offline_pack.py --bbox 79.8,8.0,80.4,13.6

Overlay-derived fields are attached by default when the local enrichment overlay is configured
(data/statewide/enriched/overlay.sqlite, or --overlay-db). Only identity-matched, documented values
linked through release_link reach the pack. Use --no-overlay for a release-only pack.

Output goes to data/out/packs/<pack_id>/ (git-ignored). Overlay-derived packs are
redistribution unresolved and may only be written under data/out/packs.
Only OSRM_URL is read from the environment or .env; no other secret is touched.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pipeline._common import PackValidationError, RoutingError  # noqa: E402
from api.v2.enrichment import load_overlay  # noqa: E402
from pipeline.v2_pack import build_region_pack, make_osrm_client, overlay_for_scope  # noqa: E402

DEFAULT_RELEASE_DB = ROOT / "data" / "statewide" / "releases" / "demo-001" / "tamil_nadu_hospitals.db"
DEFAULT_OVERLAY_DB = ROOT / "data" / "statewide" / "enriched" / "overlay.sqlite"


def _osrm_url() -> str | None:
    value = os.environ.get("OSRM_URL")
    if value:
        return value.strip()
    env_file = ROOT / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, _, val = line.partition("=")
            if key.strip() == "OSRM_URL" and val.strip():
                return val.strip().strip('"').strip("'")
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--release-db", type=Path, default=DEFAULT_RELEASE_DB)
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--district", help="exact district name from the release")
    scope.add_argument("--bbox", help="min_lon,min_lat,max_lon,max_lat")
    parser.add_argument("--k", type=int, default=5, help="nearest candidates per hospital (1..10)")
    parser.add_argument("--version", help="YYYY.MM.N; defaults to the build month")
    parser.add_argument("--rules", type=Path, default=None, help="rules YAML (default config/rules.yaml)")
    parser.add_argument("--output-dir", type=Path, default=None, help="default data/out/packs")
    parser.add_argument("--overlay-db", type=Path, default=DEFAULT_OVERLAY_DB, help="local enrichment overlay")
    parser.add_argument("--no-overlay", action="store_true", help="build a release-only pack")
    args = parser.parse_args(argv)

    url = _osrm_url()
    try:
        client = make_osrm_client(url)
        bbox = tuple(float(x) for x in args.bbox.split(",")) if args.bbox else None
        overlay = None
        if not args.no_overlay:
            overlay = overlay_for_scope(
                load_overlay(args.overlay_db),
                args.release_db,
                district=args.district,
                bbox=bbox,
            )
        result = build_region_pack(
            args.release_db,
            routing_client=client,
            output_dir=args.output_dir,
            rules_path=args.rules,
            district=args.district,
            bbox=bbox,
            k=args.k,
            version=args.version,
            overlay=overlay,
        )
    except (PackValidationError, RoutingError, ValueError) as exc:
        print(f"pack build refused: {exc}", file=sys.stderr)
        return 2
    print(f"pack: {result['pack_path']}")
    print(f"manifest: {result['manifest_path']}")
    print(f"sha256: {result['sha256']} size_bytes: {result['size_bytes']}")
    print(f"hospitals_with_overlay_fields: {result.get('hospitals_with_overlay', 0)}")
    print(
        f"hospitals: {result['hospitals']} travel_pairs: {result['travel_pairs']} "
        f"unroutable_pairs: {result['unroutable_pairs']} "
        f"excluded_without_coordinates: {result['excluded_without_coordinates']} "
        f"redistribution: {result['redistribution']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
