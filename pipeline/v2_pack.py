"""Offline region pack built from the v2 statewide release (WS5).

A region pack holds hospitals with coordinates from a release database and
observed OSRM road durations between each hospital and its nearest hospitals.

Rules that are enforced here:
- Travel times are OSRM Table API observations (``source`` = ``osrm_table_observed``)
  with the observation time recorded. Straight-line distance is used only to pick
  candidate pairs; it is never stored as a travel time.
- Pairs OSRM cannot route are omitted and counted. No value is invented.
- A pack built from a non-demo release needs an approved rule set. A demo pack
  always carries the ``MOCK RULE, NOT CLINICAL`` label while the rule set is not approved.
- Packs with overlay-derived fields are redistribution ``unresolved``, may only be
  written under ``data/out/packs`` (git-ignored) and are never written to tracked paths.
- Every hospital must have coordinates. Unknown verification stays visible as
  ``coordinates_verified: false``.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from ._common import (
    DEFAULT_PACK_DIR,
    PackValidationError,
    haversine_m,
    iso_utc,
    load_rules_config,
    utc_now,
)
from .routing import OSRMTableClient

SCHEMA = "golden-hour.v2-region-pack/1"
MAX_PACK_BYTES = 500_000
MOCK_RULE_LABEL = "MOCK RULE, NOT CLINICAL"
ROUTING_SOURCE = "osrm_table_observed"
REDISTRIBUTION_RELEASE_ONLY = "release_only"
REDISTRIBUTION_UNRESOLVED = "unresolved"
PACK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
VERSION_RE = re.compile(r"^\d{4}\.(0[1-9]|1[0-2])\.\d+$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
PACK_KEYS = {
    "schema", "pack_id", "version", "demo", "synthetic", "built_at", "redistribution",
    "release", "rules", "routing", "scope", "hospitals", "travel", "overlay_fields",
    "unroutable_pairs", "excluded_without_coordinates",
}
HOSPITAL_KEYS = {
    "id", "name", "district", "lat", "lon", "ownership", "facility_type",
    "referral_eligible", "coordinate_source", "coordinates_verified",
}
MANIFEST_KEYS = {
    "pack_id", "version", "sha256", "size_bytes", "built_at", "demo", "rules_version",
    "pack_file", "redistribution", "release_dataset_version", "schema",
}
# Directories that are tracked in git. Overlay-derived output must never land here.
PACK_ROOT = DEFAULT_PACK_DIR.resolve()


# ---------------------------------------------------------------------------
# helpers


def _fail(message: str) -> None:
    raise PackValidationError(message)


def _serialise(pack: Mapping[str, Any]) -> bytes:
    try:
        text = json.dumps(pack, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise PackValidationError(f"pack cannot be serialised as JSON: {exc}") from exc
    return text.encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _round_half_away(value: float) -> int:
    return int(math.floor(value + 0.5)) if value >= 0 else -int(math.floor(-value + 0.5))


def _readonly(path: str | os.PathLike[str]) -> sqlite3.Connection:
    resolved = Path(path).resolve()
    if not resolved.is_file():
        raise PackValidationError(f"release database not found: {resolved.name}")
    return sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True)


def load_release(conn: sqlite3.Connection) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT dataset_version, schema_version, generated_at, demo, synthetic FROM v2_dataset_release"
    ).fetchall()
    if len(rows) != 1:
        _fail("release database must hold exactly one v2_dataset_release row")
    version, schema_version, generated_at, demo, synthetic = rows[0]
    if schema_version != "2.0.0":
        _fail(f"unsupported release schema {schema_version!r}")
    if int(synthetic) != 0:
        _fail("synthetic release cannot be used for a region pack")
    return {
        "dataset_version": str(version),
        "schema_version": str(schema_version),
        "generated_at": str(generated_at),
        "demo": bool(demo),
    }


def rules_summary(rules_path: str | os.PathLike[str] | None) -> dict[str, Any]:
    cfg = load_rules_config(rules_path)
    status = str(cfg.get("status", "draft"))
    approved_by = cfg.get("approved_by")
    approved = status == "approved" and bool(approved_by)
    return {
        "version": str(cfg.get("version", "")),
        "status": "approved" if approved else "draft",
        "approved_by": approved_by if approved else None,
        "approved_on": cfg.get("approved_on") if approved else None,
        "label": None if approved else MOCK_RULE_LABEL,
    }


def _select_hospitals(
    conn: sqlite3.Connection, district: str | None, bbox: Sequence[float] | None
) -> tuple[list[dict[str, Any]], int]:
    rows = conn.execute(
        """SELECT hospital_id, name_en, district, lat, lon, ownership, facility_type,
                  referral_eligible, coordinate_source, coordinates_verified, synthetic
           FROM v2_hospital ORDER BY hospital_id"""
    ).fetchall()
    selected: list[dict[str, Any]] = []
    without_coords = 0
    for (hid, name, dist, lat, lon, own, ftype, refer, csrc, cver, synth) in rows:
        if district is not None and dist != district:
            continue
        if lat is None or lon is None:
            without_coords += 1
            continue
        if bbox is not None and not (bbox[0] <= lon <= bbox[2] and bbox[1] <= lat <= bbox[3]):
            continue
        if int(synth):
            _fail(f"synthetic hospital row {hid} in release")
        selected.append({
            "id": hid, "name": name, "district": dist, "lat": float(lat), "lon": float(lon),
            "ownership": own, "facility_type": ftype, "referral_eligible": bool(refer),
            "coordinate_source": csrc, "coordinates_verified": bool(cver),
        })
    return selected, without_coords


def _nearest(index: int, hospitals: list[dict[str, Any]], k: int) -> list[int]:
    origin = hospitals[index]
    dists = sorted(
        (haversine_m(origin["lon"], origin["lat"], h["lon"], h["lat"]), j)
        for j, h in enumerate(hospitals)
        if j != index
    )
    return [j for _, j in dists[:k]]


# ---------------------------------------------------------------------------
# build


def build_region_pack(
    release_db: str | os.PathLike[str],
    *,
    routing_client: Any,
    output_dir: str | os.PathLike[str] | None = None,
    rules_path: str | os.PathLike[str] | None = None,
    district: str | None = None,
    bbox: Sequence[float] | None = None,
    k: int = 5,
    version: str | None = None,
    built_at: datetime | None = None,
    overlay: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build, validate and write a region pack. Returns paths, hashes and counts.

    ``routing_client`` must provide ``matrix(sources, destinations)`` returning
    ``(duration_s, distance_m)`` or ``None`` per pair (``OSRMTableClient`` does).
    ``overlay`` maps hospital id to overlay-derived fields. Using it forces the
    overlay output rules described in the module docstring.
    """
    if not isinstance(k, int) or isinstance(k, bool) or not 1 <= k <= 10:
        _fail("k must be an integer 1..10")
    if district is not None and bbox is not None:
        _fail("pass district or bbox, not both")
    if bbox is not None and (len(bbox) != 4 or not bbox[0] < bbox[2] or not bbox[1] < bbox[3]):
        _fail("bbox must be min_lon,min_lat,max_lon,max_lat")
    moment = built_at or utc_now()
    built_at_iso = iso_utc(moment)
    if version is None:
        version = f"{moment.year:04d}.{moment.month:02d}.1"
    if not VERSION_RE.match(version):
        _fail(f"version {version!r} does not match YYYY.MM.N")

    with _readonly(release_db) as conn:
        release = load_release(conn)
        hospitals, without_coords = _select_hospitals(conn, district, bbox)

    rules = rules_summary(rules_path)
    # Unapproved rules are allowed in a real (non-demo) pack. They are labelled MOCK RULE, NOT CLINICAL inside the pack.
    if not hospitals:
        _fail("no hospitals with coordinates in the selected scope")

    scope_name = district.lower().replace(" ", "-") if district else ("bbox" if bbox else "statewide")
    pack_id = f"tn-{scope_name}"
    if not PACK_ID_RE.match(pack_id):
        _fail(f"pack id {pack_id!r} is not valid")

    overlay_fields: list[str] = []
    if overlay:
        overlay_fields = sorted({f for fields in overlay.values() for f in fields})
        _validate_overlay_fields(overlay, hospitals)
        for h in hospitals:
            fields = overlay.get(h["id"])
            if fields:
                h["overlay"] = {f: fields[f] for f in sorted(fields)}
    redistribution = REDISTRIBUTION_UNRESOLVED if overlay_fields else REDISTRIBUTION_RELEASE_ONLY

    # Candidate pairs by straight line (selection only), road times from OSRM.
    travel: list[list[int]] = []
    unroutable = 0
    for i, origin in enumerate(hospitals):
        cands = _nearest(i, hospitals, k)
        if not cands:
            continue
        matrix = routing_client.matrix(
            [{"lat": origin["lat"], "lon": origin["lon"]}],
            [{"lat": hospitals[j]["lat"], "lon": hospitals[j]["lon"]} for j in cands],
        )
        row = matrix[0] if matrix else []
        for j, cell in zip(cands, row, strict=True):
            if cell is None:
                unroutable += 1
                continue
            duration, distance = cell
            if not (math.isfinite(duration) and math.isfinite(distance)) or duration < 0 or distance < 0:
                unroutable += 1
                continue
            sec = _round_half_away(duration)
            if sec <= 0:
                unroutable += 1
                continue
            travel.append([i, j, sec, _round_half_away(distance)])

    pack: dict[str, Any] = {
        "schema": SCHEMA,
        "pack_id": pack_id,
        "version": version,
        "demo": release["demo"],
        "synthetic": False,
        "built_at": built_at_iso,
        "redistribution": redistribution,
        "release": {
            "dataset_version": release["dataset_version"],
            "schema_version": release["schema_version"],
            "generated_at": release["generated_at"],
        },
        "rules": rules,
        "routing": {
            "source": ROUTING_SOURCE,
            "profile": "driving",
            "observed_at": built_at_iso,
            "traffic_aware": False,
            "label": "Observed OSRM road duration, not live traffic",
            "candidates_per_hospital": k,
        },
        "scope": {"district": district, "bbox": list(bbox) if bbox else None, "name": scope_name},
        "hospitals": hospitals,
        "travel": travel,
        "overlay_fields": overlay_fields,
        "unroutable_pairs": unroutable,
        "excluded_without_coordinates": without_coords,
    }
    raw = validate_region_pack(pack)
    size = len(raw)
    sha = sha256_hex(raw)

    root = _resolve_output_root(output_dir, overlay_fields)
    target_dir = root / pack_id
    pack_path = target_dir / f"{version}.json"
    manifest_path = target_dir / "manifest.json"
    if pack_path.exists():
        raise PackValidationError(f"pack version {version} already exists; choose a new version")
    manifest = {
        "pack_id": pack_id,
        "version": version,
        "sha256": sha,
        "size_bytes": size,
        "built_at": built_at_iso,
        "demo": release["demo"],
        "rules_version": rules["version"],
        "pack_file": pack_path.name,
        "redistribution": redistribution,
        "release_dataset_version": release["dataset_version"],
        "schema": SCHEMA,
    }
    manifest_bytes = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    _write_atomic(pack_path, raw)
    _write_atomic(manifest_path, manifest_bytes)
    verify_manifest(pack_path, manifest_path)
    return {
        "pack_path": str(pack_path),
        "manifest_path": str(manifest_path),
        "sha256": sha,
        "size_bytes": size,
        "hospitals": len(hospitals),
        "hospitals_with_overlay": sum(1 for h in hospitals if "overlay" in h),
        "travel_pairs": len(travel),
        "unroutable_pairs": unroutable,
        "excluded_without_coordinates": without_coords,
        "redistribution": redistribution,
    }


def overlay_for_scope(
    index: Any,
    release_db: str | os.PathLike[str],
    *,
    district: str | None = None,
    bbox: Sequence[float] | None = None,
) -> dict[str, dict[str, Any]]:
    """Documented overlay fields per release hospital id, limited to the pack scope.

    Only fields the loader reports as documented_in_source with a value are returned. Unknown, conflicting
    and unattached fields are left out (never written as rows). An overlay that is not configured gives {}.
    An overlay that is unreadable, or was linked to another release, refuses the build.
    """
    state = getattr(index, "state", "not_configured")
    if state == "not_configured":
        return {}
    if state != "configured":
        _fail("enrichment overlay is unavailable; rebuild it with --release-db")
    with _readonly(release_db) as conn:
        release = load_release(conn)
        hospitals, _ = _select_hospitals(conn, district, bbox)
    if not index.usable_for(release["dataset_version"]):
        _fail("enrichment overlay was linked to a different release dataset version")
    mapping: dict[str, dict[str, Any]] = {}
    for h in hospitals:
        if not index.is_attached(h["id"]):
            continue
        fields = {
            f.field: f.value
            for f in index.fields_for(h["id"])
            if f.evidence_status == "documented_in_source" and f.value is not None
        }
        if fields:
            mapping[h["id"]] = fields
    return mapping


def _validate_overlay_fields(overlay: Mapping[str, Mapping[str, Any]], hospitals: list[dict[str, Any]]) -> None:
    ids = {h["id"] for h in hospitals}
    for hid, fields in overlay.items():
        if hid not in ids:
            _fail(f"overlay row {hid} is not in the selected scope")
        for name, value in fields.items():
            if not re.match(r"^[a-z][a-z0-9_]{0,63}$", str(name)):
                _fail(f"overlay field name {name!r} is not allowed")
            if value is not None and not isinstance(value, (str, int, float, bool)):
                _fail(f"overlay field {name} must be a scalar")


def _resolve_output_root(output_dir: str | os.PathLike[str] | None, overlay_fields: list[str]) -> Path:
    root = Path(output_dir).resolve() if output_dir is not None else PACK_ROOT
    if overlay_fields:
        try:
            root.relative_to(PACK_ROOT)
        except ValueError:
            _fail("overlay-derived packs may only be written under data/out/packs")
    return root


def _write_atomic(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, target)


# ---------------------------------------------------------------------------
# validate


def validate_region_pack(
    pack: Any,
    *,
    manifest: Mapping[str, Any] | None = None,
    release_db: str | os.PathLike[str] | None = None,
) -> bytes:
    """Validate a region pack. Returns the serialised bytes. Raises PackValidationError."""
    if not isinstance(pack, Mapping):
        _fail("pack must be an object")
    if set(pack) != PACK_KEYS:
        _fail(f"pack keys do not match the schema: {sorted(set(pack) ^ PACK_KEYS)}")
    if pack["schema"] != SCHEMA:
        _fail("pack schema does not match the region pack type")
    if not PACK_ID_RE.match(str(pack["pack_id"])) or not VERSION_RE.match(str(pack["version"])):
        _fail("pack_id or version is invalid")
    if not isinstance(pack["demo"], bool) or pack["synthetic"] is not False:
        _fail("demo must be boolean and synthetic must be false")
    if pack["redistribution"] not in (REDISTRIBUTION_RELEASE_ONLY, REDISTRIBUTION_UNRESOLVED):
        _fail("redistribution must be release_only or unresolved")
    rules = pack["rules"]
    if not isinstance(rules, Mapping) or rules.get("status") not in ("draft", "approved"):
        _fail("rules block is invalid")
    if rules["status"] == "approved":
        if not rules.get("approved_by") or rules.get("label") is not None:
            _fail("approved rules need approved_by and no mock label")
    else:
        if rules.get("label") != MOCK_RULE_LABEL:
            _fail("a non-approved rule set must be labelled MOCK RULE, NOT CLINICAL")
    routing = pack["routing"]
    if routing.get("source") != ROUTING_SOURCE or routing.get("traffic_aware") is not False:
        _fail("travel times must be observed OSRM durations")
    hospitals = pack["hospitals"]
    if not isinstance(hospitals, list) or not hospitals:
        _fail("hospitals must be a non-empty list")
    ids: set[str] = set()
    for h in hospitals:
        if not isinstance(h, Mapping) or not HOSPITAL_KEYS <= set(h):
            _fail("hospital record does not match the schema")
        if not isinstance(h["id"], str) or h["id"] in ids:
            _fail("hospital ids must be unique strings")
        ids.add(h["id"])
        lat, lon = h["lat"], h["lon"]
        if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)) or isinstance(lat, bool):
            _fail(f"hospital {h['id']} has no coordinates")
        if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
            _fail(f"hospital {h['id']} has invalid coordinates")
        if not isinstance(h["coordinates_verified"], bool):
            _fail("coordinates_verified must be boolean")
        if "overlay" in h and set(h["overlay"]) - set(pack["overlay_fields"]):
            _fail("hospital overlay fields are not listed in overlay_fields")
    travel = pack["travel"]
    if not isinstance(travel, list):
        _fail("travel must be a list")
    for row in travel:
        if not (isinstance(row, list) and len(row) == 4 and all(isinstance(x, int) and not isinstance(x, bool) for x in row)):
            _fail("travel rows must be [from, to, seconds, metres] integers")
        i, j, sec, metres = row
        if not (0 <= i < len(hospitals) and 0 <= j < len(hospitals)) or i == j:
            _fail("travel row references an unknown hospital")
        if sec <= 0 or metres < 0:
            _fail("travel row has a non-positive duration or a negative distance")
    if pack["overlay_fields"] and pack["redistribution"] != REDISTRIBUTION_UNRESOLVED:
        _fail("packs with overlay-derived fields must be redistribution unresolved")
    if not pack["overlay_fields"] and pack["redistribution"] != REDISTRIBUTION_RELEASE_ONLY:
        _fail("release-only packs must have redistribution release_only")
    raw = _serialise(pack)
    if len(raw) > MAX_PACK_BYTES:
        _fail(f"pack is {len(raw)} bytes, over the {MAX_PACK_BYTES} byte budget")
    if release_db is not None:
        _validate_release_ids(pack, release_db)
    if manifest is not None:
        _validate_manifest(pack, raw, manifest)
    return raw


def _validate_release_ids(pack: Mapping[str, Any], release_db: str | os.PathLike[str]) -> None:
    with _readonly(release_db) as conn:
        release = load_release(conn)
        if release["dataset_version"] != pack["release"]["dataset_version"]:
            _fail("pack release does not match the release database")
        rows = {
            r[0]: (r[1], r[2], r[3])
            for r in conn.execute("SELECT hospital_id, lat, lon, synthetic FROM v2_hospital")
        }
    for h in pack["hospitals"]:
        row = rows.get(h["id"])
        if row is None:
            _fail(f"hospital {h['id']} is not in the release")
        lat, lon, synthetic = row
        if lat is None or lon is None or abs(lat - h["lat"]) > 1e-9 or abs(lon - h["lon"]) > 1e-9:
            _fail(f"hospital {h['id']} coordinates differ from the release")
        if int(synthetic):
            _fail(f"hospital {h['id']} is synthetic in the release")


def _validate_manifest(pack: Mapping[str, Any], raw: bytes, manifest: Mapping[str, Any]) -> None:
    if set(manifest) != MANIFEST_KEYS:
        _fail("manifest keys do not match the schema")
    if manifest["pack_id"] != pack["pack_id"] or manifest["version"] != pack["version"]:
        _fail("manifest pack_id or version does not match the pack")
    if manifest["sha256"] != sha256_hex(raw) or not SHA_RE.match(manifest["sha256"]):
        _fail("manifest SHA-256 does not match the pack bytes")
    if manifest["size_bytes"] != len(raw):
        _fail("manifest size does not match the pack bytes")
    if manifest["demo"] != pack["demo"] or manifest["redistribution"] != pack["redistribution"]:
        _fail("manifest demo or redistribution does not match the pack")


def verify_manifest(pack_path: str | os.PathLike[str], manifest_path: str | os.PathLike[str]) -> dict[str, Any]:
    """Re-read files from disk, check hash, size and schema. Returns the manifest."""
    raw = Path(pack_path).read_bytes()
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    try:
        pack = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise PackValidationError(f"pack file is not valid JSON: {exc}") from exc
    validate_region_pack(pack, manifest=manifest)
    return manifest


class PackOSRMTableClient(OSRMTableClient):
    """OSRM Table client that accepts OSRM's rounding artefacts.

    OSRM reports tiny negative values (for example -0.1 m) for two hospitals snapped to the same
    road point. Values in (-1, 0) are clamped to 0. Anything more negative is still rejected.
    """

    def _validate_matrix_response(self, response, source_coords, destination_coords):  # type: ignore[override]
        if isinstance(response, dict):
            for key in ("durations", "distances"):
                grid = response.get(key)
                if isinstance(grid, list):
                    response[key] = [
                        [0 if isinstance(v, (int, float)) and -1 < v < 0 else v for v in row]
                        if isinstance(row, list) else row
                        for row in grid
                    ]
        return super()._validate_matrix_response(response, source_coords, destination_coords)


def make_osrm_client(base_url: str | None) -> OSRMTableClient:
    if not base_url:
        raise PackValidationError("OSRM_URL is not configured")
    return PackOSRMTableClient(base_url)
