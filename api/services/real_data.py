"""Read-only loaders for the real pipeline outputs (packs, gap GeoJSON, exceptions).

Nothing is computed or mocked here beyond the same stretch/summary grouping used by
web/dashboard/src/features/gapmap/gapMath.ts (stretchesFrom, summarise).
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from api import settings

CORRIDOR_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
VERSION_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _check_corridor(corridor: str) -> None:
    if not CORRIDOR_RE.match(corridor):
        raise HTTPException(404, f"Unknown corridor '{corridor}'.")


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise HTTPException(500, "Stored data could not be read.") from exc


# ---- packs ----
def load_manifest(corridor: str) -> dict[str, Any]:
    _check_corridor(corridor)
    path = Path(settings.PACK_DIR) / corridor / "manifest.json"
    if not path.is_file():
        raise HTTPException(404, f"No pack is published for corridor '{corridor}'.")
    manifest = _read_json(path)
    if not isinstance(manifest, dict) or "version" not in manifest or "sha256" not in manifest:
        raise HTTPException(500, "Pack manifest is malformed.")
    return manifest


def pack_bytes(corridor: str, version: str) -> bytes:
    manifest = load_manifest(corridor)
    if not VERSION_RE.match(version):
        raise HTTPException(404, f"Unknown pack version '{version}'.")
    path = Path(settings.PACK_DIR) / corridor / f"{version}.json"
    if not path.is_file():
        raise HTTPException(404, f"Unknown pack version '{version}' for corridor '{corridor}'.")
    data = path.read_bytes()
    if version == manifest["version"]:
        # The served bytes must match the manifest pointer exactly (sha256 and size).
        if hashlib.sha256(data).hexdigest() != manifest["sha256"] or len(data) != manifest.get("size_bytes", len(data)):
            raise HTTPException(500, "Pack integrity check failed: file does not match manifest.")
    return data


# ---- gaps ----
def load_gap_collection(corridor: str, category: str, period: str) -> dict[str, Any]:
    _check_corridor(corridor)
    corridor_dir = Path(settings.GAPS_DIR) / corridor
    if not corridor_dir.is_dir():
        raise HTTPException(404, f"Unknown corridor '{corridor}'.")
    path = corridor_dir / f"{category}_{period}.geojson"
    if not path.is_file():
        raise HTTPException(404, f"No gap output for category '{category}' and period '{period}'.")
    data = _read_json(path)
    if not isinstance(data, dict) or "features" not in data or "summary" not in data:
        raise HTTPException(500, "Gap output is malformed.")
    return data


def _round1(n: float) -> float:
    # Matches JS Math.round(n * 10) / 10 for the non-negative values used here.
    return math.floor(n * 10 + 0.5) / 10


def _median(xs: list[float]) -> float:
    if not xs:
        return 0.0
    s = sorted(xs)
    m = len(s) // 2
    return s[m] if len(s) % 2 else (s[m - 1] + s[m]) / 2


def filter_features(features: list[dict], dir_: str | None) -> list[dict]:
    if dir_ is None:
        return features
    return [f for f in features if f.get("properties", {}).get("dir") == dir_]


def summarise(features: list[dict], base: dict[str, Any]) -> dict[str, Any]:
    gaps = [f["properties"]["gap_min"] for f in features if f["properties"].get("gap_min") is not None]
    return {
        **{k: base[k] for k in ("corridor", "category", "period") if k in base},
        "total_km": len(features),
        "km_with_gap": len(gaps),
        "median_gap_min": _round1(_median(gaps)),
        "worst_gap_min": max(gaps) if gaps else 0,
        "km_over_10": sum(1 for g in gaps if g > 10),
        "km_over_20": sum(1 for g in gaps if g > 20),
        "km_over_30": sum(1 for g in gaps if g > 30),
    }


def stretches_from(features: list[dict], min_gap: float) -> list[dict[str, Any]]:
    """Contiguous kilometres per direction with gap_min >= min_gap, worst first (gapMath.ts stretchesFrom)."""
    out: list[dict[str, Any]] = []
    for dir_ in ("F", "R"):
        pts = sorted(
            (f for f in features
             if f["properties"].get("dir") == dir_ and f["properties"].get("gap_min") is not None and f["properties"]["gap_min"] >= min_gap),
            key=lambda f: f["properties"]["km"],
        )
        run: list[dict] = []

        def close() -> None:
            if not run:
                return
            g = [f["properties"]["gap_min"] for f in run]
            out.append({
                "dir": dir_,
                "km_from": run[0]["properties"]["km"],
                "km_to": run[-1]["properties"]["km"] + 1,
                "length_km": len(run),
                "max_gap_min": max(g),
                "mean_gap_min": _round1(sum(g) / len(g)),
            })
            run.clear()

        for f in pts:
            if run and f["properties"]["km"] - run[-1]["properties"]["km"] != 1:
                close()
            run.append(f)
        close()
    return sorted(out, key=lambda s: s["max_gap_min"], reverse=True)


# ---- exceptions ----
def load_exceptions(corridor: str) -> dict[str, Any]:
    _check_corridor(corridor)
    path = Path(settings.EXCEPTIONS_PATH)
    if not path.is_file():
        raise HTTPException(404, f"No exceptions are published for corridor '{corridor}'.")
    data = _read_json(path)
    if not isinstance(data, dict) or data.get("corridor") != corridor:
        raise HTTPException(404, f"No exceptions are published for corridor '{corridor}'.")
    now = datetime.now(UTC)
    active = []
    for exc in data.get("exceptions", []):
        try:
            until = datetime.fromisoformat(str(exc.get("until_ts")).replace("Z", "+00:00"))
            if until.tzinfo is None:
                until = until.replace(tzinfo=UTC)
        except ValueError:
            continue
        if until >= now:
            active.append(exc)
    return {"corridor": data["corridor"], "generated_at": data.get("generated_at"), "exceptions": active}
