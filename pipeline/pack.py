"""Offline data-pack builder, validator and release helpers (M2-06).

The pack format is frozen in ``contracts/api.types.ts`` (``Pack``/``Manifest``).
Pack bytes are compact UTF-8 JSON with sorted/deterministic structures; the
manifest SHA-256 and size are always derived from those exact bytes.
"""

from __future__ import annotations

import copy
import gzip
import hashlib
import json
import math
import os
import re
import secrets
import sqlite3
import time
from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from ._common import (
    DEFAULT_PACK_DIR,
    ROOT,
    VALID_CAPABILITIES,
    VALID_CATEGORIES,
    VALID_DIRS,
    VALID_LEVELS,
    VALID_OWNERSHIPS,
    DataError,
    PackError,
    PackValidationError,
    PackVersionError,
    PipelineError,
    connection_scope,
    iso_utc,
    load_corridor,
    load_demand_points,
    load_hospitals,
    load_rules,
    load_speeds_config,
    next_pack_version,
    require_positive_number,
    resolve_run,
    round_half_away,
    utc_now,
    validate_demand_points,
)

MAX_PACK_BYTES = 500_000
MAX_PACK_COMPRESSED_BYTES = 500_000
PACK_VERSION_RE = re.compile(r"^\d{4}\.(0[1-9]|1[0-2])\.\d+$")
POINT_ID_RE = re.compile(r"^P(\d{4})([FR])$")
TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
VERIFICATION_VALUES = ("designated_not_verified", "verified_recent", "stale")
RULE_KEYS = {
    "version",
    "status",
    "approved_by",
    "approved_on",
    "thresholds",
    "triage",
    "destination",
    "required_capabilities",
}
PACK_KEYS = {
    "pack_id",
    "version",
    "demo",
    "synthetic",
    "built_at",
    "osm_date",
    "rules_version",
    "corridor",
    "rules",
    "speed",
    "hospitals",
    "points",
    "h2h",
}
PACK_REQUIRED_KEYS = PACK_KEYS - {"synthetic"}
MANIFEST_KEYS = {
    "pack_id",
    "version",
    "sha256",
    "size_bytes",
    "built_at",
    "demo",
    "rules_version",
    "pack_url",
}


# ---------------------------------------------------------------------------
# Serialization / small validators


def _serialise_pack(pack: Mapping[str, Any]) -> bytes:
    try:
        return json.dumps(
            pack,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise PackValidationError(f"pack cannot be serialised as UTF-8 JSON: {exc}") from exc


def _serialise_manifest(manifest: Mapping[str, Any]) -> bytes:
    try:
        return (
            json.dumps(
                manifest,
                ensure_ascii=False,
                indent=2,
                allow_nan=False,
            )
            + "\n"
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise PackValidationError(f"manifest cannot be serialised: {exc}") from exc


def _fail(message: str) -> None:
    raise PackValidationError(message)


def _is_finite_number(value: Any) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(float(value))
    )


def _require_number(value: Any, name: str, *, non_negative: bool = False) -> float:
    if not _is_finite_number(value):
        _fail(f"{name} must be a finite number")
    number = float(value)
    if non_negative and number < 0:
        _fail(f"{name} must be non-negative")
    return number


def _require_integer_like(value: Any, name: str, *, non_negative: bool = True) -> int:
    number = _require_number(value, name, non_negative=non_negative)
    if not number.is_integer():
        _fail(f"{name} must be a whole number")
    return int(number)


def _require_bool(value: Any, name: str) -> bool:
    if not isinstance(value, bool):
        _fail(f"{name} must be a boolean")
    return value


def _require_str(value: Any, name: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        _fail(f"{name} must be a string")
    if not allow_empty and not value.strip():
        _fail(f"{name} must be non-empty")
    return value


def _require_keys(
    obj: Any, name: str, required: set[str], allowed: set[str] | None = None
) -> Mapping[str, Any]:
    if not isinstance(obj, Mapping):
        _fail(f"{name} must be an object")
    keys = set(obj.keys())
    missing = required - keys
    if missing:
        _fail(f"{name} is missing keys: {', '.join(sorted(missing))}")
    if allowed is not None:
        extra = keys - allowed
        if extra:
            _fail(f"{name} has unknown keys: {', '.join(sorted(extra))}")
    return obj


def _require_iso_utc(value: Any, name: str) -> datetime:
    text = _require_str(value, name)
    if not text.endswith("Z"):
        _fail(f"{name} must be an ISO 8601 UTC timestamp ending in Z")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise PackValidationError(f"{name} is not a valid ISO timestamp: {value!r}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() != UTC.utcoffset(parsed):
        _fail(f"{name} must be UTC")
    return parsed


def _require_date(value: Any, name: str) -> str:
    text = _require_str(value, name)
    if not DATE_RE.match(text):
        _fail(f"{name} must be YYYY-MM-DD")
    try:
        date.fromisoformat(text)
    except ValueError as exc:
        raise PackValidationError(f"{name} is not a valid date: {value!r}") from exc
    return text


def _require_hhmm(value: Any, name: str) -> str:
    text = _require_str(value, name)
    if not TIME_RE.match(text):
        _fail(f"{name} must be HH:MM (24-hour)")
    return text


def _require_now(now: datetime | str | None) -> datetime:
    if now is None:
        return utc_now()
    if isinstance(now, str):
        try:
            parsed = datetime.fromisoformat(now)
        except ValueError as exc:
            raise PackError(f"invalid timestamp: {now!r}") from exc
    elif isinstance(now, datetime):
        parsed = now
    else:
        raise PackError("now must be a datetime or ISO timestamp")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# Pack schema validation


def _validate_rules(rules: Any) -> Mapping[str, Any]:
    obj = _require_keys(rules, "rules", RULE_KEYS, RULE_KEYS)
    version = _require_str(obj["version"], "rules.version")
    status = obj["status"]
    if status not in ("draft", "approved"):
        _fail("rules.status must be draft or approved")
    approved_by = obj["approved_by"]
    if approved_by is not None:
        _require_str(approved_by, "rules.approved_by")
    approved_on = obj["approved_on"]
    if approved_on is not None:
        _require_date(approved_on, "rules.approved_on")
    if status == "approved" and (approved_by is None or approved_on is None):
        _fail("approved rules require approved_by and approved_on")

    thresholds = _require_keys(
        obj["thresholds"],
        "rules.thresholds",
        {"red_l1_max_km", "off_corridor_m", "gps_max_error_m", "stale_data_days"},
        {"red_l1_max_km", "off_corridor_m", "gps_max_error_m", "stale_data_days"},
    )
    for key in ("red_l1_max_km", "off_corridor_m", "gps_max_error_m", "stale_data_days"):
        value = _require_number(thresholds[key], f"rules.thresholds.{key}", non_negative=True)
        if key == "red_l1_max_km" and value <= 0:
            _fail("rules.thresholds.red_l1_max_km must be positive")
        if key == "gps_max_error_m" and value <= 0:
            _fail("rules.thresholds.gps_max_error_m must be positive")

    triage = _require_keys(obj["triage"], "rules.triage", {"tiles"}, {"tiles"})
    tiles = triage["tiles"]
    if not isinstance(tiles, list) or not tiles:
        _fail("rules.triage.tiles must be a non-empty list")
    seen_tiles: set[str] = set()
    for index, tile in enumerate(tiles):
        text = _require_str(tile, f"rules.triage.tiles[{index}]")
        if text in seen_tiles:
            _fail(f"duplicate triage tile: {text}")
        seen_tiles.add(text)

    dest = _require_keys(
        obj["destination"],
        "rules.destination",
        {"red", "yellow", "green"},
        {"red", "yellow", "green"},
    )
    red = _require_keys(
        dest["red"],
        "rules.destination.red",
        {"definitive_level", "stabilise_levels"},
        {"definitive_level", "stabilise_levels"},
    )
    if isinstance(red["definitive_level"], bool) or red["definitive_level"] != 1:
        _fail("rules.destination.red.definitive_level must be 1")
    stab = red["stabilise_levels"]
    if not isinstance(stab, list):
        _fail("rules.destination.red.stabilise_levels must be a list")
    seen_stab: set[int] = set()
    for index, level in enumerate(stab):
        if isinstance(level, bool) or not isinstance(level, int) or level not in (2, 3):
            _fail(f"rules.destination.red.stabilise_levels[{index}] must be 2 or 3")
        if level in seen_stab:
            _fail("duplicate stabilise level")
        seen_stab.add(level)
    for colour in ("yellow", "green"):
        item = _require_keys(
            dest[colour],
            f"rules.destination.{colour}",
            {"prefer"},
            {"prefer"},
        )
        prefer = _require_keys(
            item["prefer"],
            f"rules.destination.{colour}.prefer",
            {"ownership", "levels"},
            {"ownership", "levels"},
        )
        if prefer["ownership"] not in VALID_OWNERSHIPS:
            _fail(f"rules.destination.{colour}.prefer.ownership is invalid")
        levels = prefer["levels"]
        if not isinstance(levels, list) or not levels:
            _fail(f"rules.destination.{colour}.prefer.levels must be a non-empty list")
        seen_levels: set[int] = set()
        for index, level in enumerate(levels):
            if isinstance(level, bool) or not isinstance(level, int) or level not in VALID_LEVELS:
                _fail(f"rules.destination.{colour}.prefer.levels[{index}] is invalid")
            if level in seen_levels:
                _fail("duplicate preferred level")
            seen_levels.add(level)

    caps = _require_keys(
        obj["required_capabilities"],
        "rules.required_capabilities",
        set(VALID_CATEGORIES),
        set(VALID_CATEGORIES),
    )
    for colour in VALID_CATEGORIES:
        values = caps[colour]
        if not isinstance(values, list):
            _fail(f"rules.required_capabilities.{colour} must be a list")
        seen_caps: set[str] = set()
        for index, capability in enumerate(values):
            if capability not in VALID_CAPABILITIES:
                _fail(f"invalid capability at rules.required_capabilities.{colour}[{index}]")
            if capability in seen_caps:
                _fail("duplicate required capability")
            seen_caps.add(capability)
    if not version:
        _fail("rules.version must be non-empty")
    return obj


def _validate_pack_dict(pack: Any) -> Mapping[str, Any]:
    obj = _require_keys(pack, "pack", PACK_REQUIRED_KEYS, PACK_KEYS)
    pack_id = _require_str(obj["pack_id"], "pack_id")
    version = _require_str(obj["version"], "version")
    if not PACK_VERSION_RE.match(version):
        _fail("version must match YYYY.MM.N")
    _require_bool(obj["demo"], "demo")
    if "synthetic" in obj:
        _require_bool(obj["synthetic"], "synthetic")
    _require_iso_utc(obj["built_at"], "built_at")
    _require_date(obj["osm_date"], "osm_date")
    rules_version = _require_str(obj["rules_version"], "rules_version")

    corridor = _require_keys(
        obj["corridor"],
        "corridor",
        {"id", "name", "highway", "km_min", "km_max", "dir_labels"},
        {"id", "name", "highway", "km_min", "km_max", "dir_labels"},
    )
    corridor_id = _require_str(corridor["id"], "corridor.id")
    if corridor_id != pack_id:
        _fail("corridor.id must match pack_id")
    _require_str(corridor["name"], "corridor.name")
    _require_str(corridor["highway"], "corridor.highway")
    km_min = _require_number(corridor["km_min"], "corridor.km_min")
    km_max = _require_number(corridor["km_max"], "corridor.km_max")
    if km_max <= km_min:
        _fail("corridor.km_max must be greater than km_min")
    dir_labels = _require_keys(
        corridor["dir_labels"],
        "corridor.dir_labels",
        {"F", "R"},
        {"F", "R"},
    )
    for direction in VALID_DIRS:
        label = _require_keys(
            dir_labels[direction],
            f"corridor.dir_labels.{direction}",
            {"en", "ta"},
            {"en", "ta"},
        )
        _require_str(label["en"], f"corridor.dir_labels.{direction}.en", allow_empty=True)
        _require_str(label["ta"], f"corridor.dir_labels.{direction}.ta", allow_empty=True)

    rules = _validate_rules(obj["rules"])
    if str(rules["version"]) != rules_version:
        _fail("rules_version must match rules.version")
    if obj["demo"] is False and rules["status"] != "approved":
        _fail("non-demo packs require an approved rule set")

    speed = _require_keys(
        obj["speed"],
        "speed",
        {"day", "night", "night_from", "night_to"},
        {"day", "night", "night_from", "night_to"},
    )
    for key in ("day", "night"):
        value = _require_number(speed[key], f"speed.{key}")
        if value <= 0:
            _fail(f"speed.{key} must be positive")
    _require_hhmm(speed["night_from"], "speed.night_from")
    _require_hhmm(speed["night_to"], "speed.night_to")

    hospitals_obj = obj["hospitals"]
    if not isinstance(hospitals_obj, Mapping) or not hospitals_obj:
        _fail("hospitals must be a non-empty object")
    hospital_levels: dict[str, int] = {}
    hospital_ownership: dict[str, str] = {}
    for hospital_id, hospital in hospitals_obj.items():
        if not isinstance(hospital_id, str) or not hospital_id:
            _fail("hospital ids must be non-empty strings")
        item = _require_keys(
            hospital,
            f"hospitals.{hospital_id}",
            {
                "name",
                "lat",
                "lon",
                "level",
                "ownership",
                "phone",
                "is_emergency",
                "verification",
                "source",
                "source_date",
            },
            {
                "name",
                "lat",
                "lon",
                "level",
                "ownership",
                "phone",
                "is_emergency",
                "verification",
                "source",
                "source_date",
            },
        )
        name = _require_keys(
            item["name"],
            f"hospitals.{hospital_id}.name",
            {"en", "ta"},
            {"en", "ta"},
        )
        _require_str(name["en"], f"hospitals.{hospital_id}.name.en")
        _require_str(name["ta"], f"hospitals.{hospital_id}.name.ta", allow_empty=True)
        lat = _require_number(item["lat"], f"hospitals.{hospital_id}.lat")
        lon = _require_number(item["lon"], f"hospitals.{hospital_id}.lon")
        if not -90.0 <= lat <= 90.0:
            _fail(f"hospitals.{hospital_id}.lat out of range")
        if not -180.0 <= lon <= 180.0:
            _fail(f"hospitals.{hospital_id}.lon out of range")
        level = item["level"]
        if isinstance(level, bool) or not isinstance(level, int) or level not in VALID_LEVELS:
            _fail(f"hospitals.{hospital_id}.level must be 1, 2 or 3")
        ownership = item["ownership"]
        if ownership not in VALID_OWNERSHIPS:
            _fail(f"hospitals.{hospital_id}.ownership is invalid")
        phone = item["phone"]
        if phone is not None:
            _require_str(phone, f"hospitals.{hospital_id}.phone")
        _require_bool(item["is_emergency"], f"hospitals.{hospital_id}.is_emergency")
        if item["verification"] not in VERIFICATION_VALUES:
            _fail(f"hospitals.{hospital_id}.verification is invalid")
        _require_str(item["source"], f"hospitals.{hospital_id}.source")
        _require_date(item["source_date"], f"hospitals.{hospital_id}.source_date")
        hospital_levels[hospital_id] = level
        hospital_ownership[hospital_id] = ownership

    points = obj["points"]
    if not isinstance(points, list) or not points:
        _fail("points must be a non-empty list")
    seen_point_ids: set[str] = set()
    seen_segments: set[tuple[float, str]] = set()
    for index, point in enumerate(points):
        item = _require_keys(
            point,
            f"points[{index}]",
            {"id", "km", "dir", "lat", "lon", "cands"},
            {"id", "km", "dir", "lat", "lon", "cands"},
        )
        point_id = _require_str(item["id"], f"points[{index}].id")
        match = POINT_ID_RE.match(point_id)
        if not match:
            _fail(f"points[{index}].id {point_id!r} does not follow FD-9")
        if point_id in seen_point_ids:
            _fail(f"duplicate demand-point id: {point_id}")
        seen_point_ids.add(point_id)
        direction = item["dir"]
        if direction not in VALID_DIRS:
            _fail(f"points[{index}].dir is invalid")
        km = _require_number(item["km"], f"points[{index}].km")
        if not km_min - 1e-9 <= km <= km_max + 1e-9:
            _fail(f"points[{index}].km is outside corridor bounds")
        expected_digits = round_half_away(max(0.0, km * 10.0))
        if expected_digits > 9999:
            _fail(f"points[{index}].km cannot be represented by FD-9")
        expected_id = f"P{expected_digits:04d}{direction}"
        if point_id != expected_id:
            _fail(
                f"points[{index}].id {point_id!r} does not match FD-9 id "
                f"{expected_id!r} for km {km} dir {direction}"
            )
        if (km, direction) in seen_segments:
            _fail(f"duplicate directional demand segment at km {km} dir {direction}")
        seen_segments.add((km, direction))
        lat = _require_number(item["lat"], f"points[{index}].lat")
        lon = _require_number(item["lon"], f"points[{index}].lon")
        if not -90.0 <= lat <= 90.0 or not -180.0 <= lon <= 180.0:
            _fail(f"points[{index}] coordinates out of range")
        cands = item["cands"]
        if not isinstance(cands, list):
            _fail(f"points[{index}].cands must be a list")
        seen_cands: set[str] = set()
        group_counts: dict[tuple[int, str], int] = {}
        for cand_index, cand in enumerate(cands):
            if not isinstance(cand, (list, tuple)) or len(cand) != 3:
                _fail(f"points[{index}].cands[{cand_index}] must be [hospital_id, seconds, metres]")
            hospital_id = _require_str(
                cand[0], f"points[{index}].cands[{cand_index}][0]"
            )
            if hospital_id not in hospitals_obj:
                _fail(
                    f"points[{index}].cands[{cand_index}] references unknown hospital "
                    f"{hospital_id!r}"
                )
            if hospital_id in seen_cands:
                _fail(f"duplicate candidate {hospital_id!r} at {point_id}")
            seen_cands.add(hospital_id)
            _require_integer_like(cand[1], f"points[{index}].cands[{cand_index}][1]")
            _require_integer_like(cand[2], f"points[{index}].cands[{cand_index}][2]")
            group = (hospital_levels[hospital_id], hospital_ownership[hospital_id])
            group_counts[group] = group_counts.get(group, 0) + 1
            if group_counts[group] > 3:
                _fail(
                    f"points[{index}] keeps more than 3 candidates for group {group}"
                )

    h2h = obj["h2h"]
    if not isinstance(h2h, Mapping):
        _fail("h2h must be an object")
    for from_id, destinations in h2h.items():
        if from_id not in hospitals_obj:
            _fail(f"h2h references unknown hospital {from_id!r}")
        if not isinstance(destinations, Mapping):
            _fail(f"h2h.{from_id} must be an object")
        for to_id, pair in destinations.items():
            if to_id not in hospitals_obj:
                _fail(f"h2h.{from_id} references unknown hospital {to_id!r}")
            if to_id == from_id:
                _fail(f"h2h cannot route hospital {from_id} to itself")
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                _fail(f"h2h.{from_id}.{to_id} must be [seconds, metres]")
            _require_integer_like(pair[0], f"h2h.{from_id}.{to_id}[0]")
            _require_integer_like(pair[1], f"h2h.{from_id}.{to_id}[1]")

    # Required second-leg routes: any stabilise-level candidate paired with a
    # definitive-level candidate at the same demand point.
    red_rules = rules["destination"]["red"]
    stab_levels = set(red_rules["stabilise_levels"])
    definitive_level = int(red_rules["definitive_level"])
    for point in points:
        levels = {
            cand[0]: hospital_levels[cand[0]]
            for cand in point["cands"]
        }
        stabs = [h for h, lvl in levels.items() if lvl in stab_levels]
        l1s = [h for h, lvl in levels.items() if lvl == definitive_level]
        for stab_id in stabs:
            for l1_id in l1s:
                if stab_id == l1_id:
                    continue
                nested = h2h.get(stab_id)
                if not isinstance(nested, Mapping) or l1_id not in nested:
                    _fail(f"h2h is missing required second-leg route {stab_id}->{l1_id}")
    return obj


def _validate_manifest_dict(
    manifest: Any, pack: Mapping[str, Any], raw_bytes: bytes
) -> Mapping[str, Any]:
    obj = _require_keys(manifest, "manifest", MANIFEST_KEYS, MANIFEST_KEYS)
    if obj["pack_id"] != pack["pack_id"]:
        _fail("manifest.pack_id does not match pack_id")
    if obj["version"] != pack["version"]:
        _fail("manifest.version does not match pack version")
    if obj["built_at"] != pack["built_at"]:
        _fail("manifest.built_at does not match pack built_at")
    if obj["demo"] is not pack["demo"]:
        _fail("manifest.demo does not match pack demo")
    if obj["rules_version"] != pack["rules_version"]:
        _fail("manifest.rules_version does not match pack rules_version")
    _require_iso_utc(obj["built_at"], "manifest.built_at")
    if not isinstance(obj["sha256"], str) or not SHA_RE.match(obj["sha256"]):
        _fail("manifest.sha256 must be 64 lowercase hex characters")
    expected_sha = _sha256(raw_bytes)
    if obj["sha256"] != expected_sha:
        _fail("manifest sha256 does not match pack bytes")
    size = _require_integer_like(obj["size_bytes"], "manifest.size_bytes")
    if size != len(raw_bytes):
        _fail("manifest size_bytes does not match pack bytes")
    expected_url = f"/v1/packs/{pack['pack_id']}/{pack['version']}"
    if obj["pack_url"] != expected_url:
        _fail("manifest.pack_url does not match pack version path")
    return obj


def _validate_size(raw_bytes: bytes) -> tuple[int, int]:
    raw_size = len(raw_bytes)
    if raw_size >= MAX_PACK_BYTES:
        _fail(
            f"pack raw size {raw_size} bytes exceeds budget (< {MAX_PACK_BYTES} bytes)"
        )
    try:
        compressed_size = len(gzip.compress(raw_bytes, mtime=0))
    except OSError as exc:  # pragma: no cover - gzip should not fail normally
        raise PackValidationError(f"cannot measure compressed pack size: {exc}") from exc
    if compressed_size >= MAX_PACK_COMPRESSED_BYTES:
        _fail(
            f"pack compressed size {compressed_size} bytes exceeds budget "
            f"(< {MAX_PACK_COMPRESSED_BYTES} bytes)"
        )
    return raw_size, compressed_size


def _validate_db_gates(conn: sqlite3.Connection, pack: Mapping[str, Any]) -> None:
    for hospital_id in pack["hospitals"]:
        row = conn.execute(
            "SELECT h.id, h.coords_checked, h.source_id, s.name AS source_name, "
            "(SELECT MIN(d.level) FROM designation d WHERE d.hospital_id = h.id) AS level "
            "FROM hospital h LEFT JOIN source s ON s.id = h.source_id "
            "WHERE h.id = ?",
            (hospital_id,),
        ).fetchone()
        if row is None:
            _fail(f"pack hospital {hospital_id} does not exist in the database")
        if not row["coords_checked"]:
            _fail(f"pack hospital {hospital_id} has unchecked coordinates")
        if row["source_id"] is None or not row["source_name"]:
            _fail(f"pack hospital {hospital_id} has no source provenance")
        if row["level"] is None:
            _fail(f"pack hospital {hospital_id} has no designation")
        if int(row["level"]) != int(pack["hospitals"][hospital_id]["level"]):
            _fail(f"pack hospital {hospital_id} level does not match designations")


def validate(
    pack: Mapping[str, Any] | str | os.PathLike[str],
    manifest: Mapping[str, Any] | str | os.PathLike[str] | None = None,
    *,
    pack_path: str | os.PathLike[str] | None = None,
    manifest_path: str | os.PathLike[str] | None = None,
    conn: sqlite3.Connection | str | os.PathLike[str] | None = None,
) -> bool:
    """Validate a ``Pack`` and optional ``Manifest`` against the frozen contract.

    ``pack`` may be a dict or a path to a JSON file.  When a path (or
    ``pack_path``) is available its exact bytes are used for SHA-256/size
    checks.  Raises ``PackValidationError``/``PackVersionError`` on failure and
    returns ``True`` when valid.
    """
    if manifest_path is not None:
        if manifest is not None:
            raise PackValidationError("pass manifest or manifest_path, not both")
        manifest = manifest_path
    raw_bytes: bytes | None = None
    if isinstance(pack, (str, os.PathLike)):
        path = Path(pack)
        try:
            raw_bytes = path.read_bytes()
        except OSError as exc:
            raise PackValidationError(f"cannot read pack file {path}: {exc}") from exc
        try:
            pack_obj = json.loads(raw_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise PackValidationError(f"pack file is not valid UTF-8 JSON: {exc}") from exc
    else:
        pack_obj = pack
        if pack_path is not None:
            path = Path(pack_path)
            try:
                raw_bytes = path.read_bytes()
            except OSError as exc:
                raise PackValidationError(f"cannot read pack file {path}: {exc}") from exc
    if not isinstance(pack_obj, Mapping):
        raise PackValidationError("pack must be a JSON object")
    _validate_pack_dict(pack_obj)
    if raw_bytes is None:
        raw_bytes = _serialise_pack(pack_obj)
    _validate_size(raw_bytes)

    if manifest is not None:
        if isinstance(manifest, (str, os.PathLike)):
            mpath = Path(manifest)
            try:
                manifest_bytes = mpath.read_bytes()
            except OSError as exc:
                raise PackValidationError(
                    f"cannot read manifest file {mpath}: {exc}"
                ) from exc
            try:
                manifest_obj = json.loads(manifest_bytes.decode("utf-8"))
            except (UnicodeDecodeError, ValueError) as exc:
                raise PackValidationError(
                    f"manifest file is not valid UTF-8 JSON: {exc}"
                ) from exc
        else:
            manifest_obj = manifest
        _validate_manifest_dict(manifest_obj, pack_obj, raw_bytes)

    if conn is not None:
        with connection_scope(conn, require_exists=True) as con:
            _validate_db_gates(con, pack_obj)
    return True


# ---------------------------------------------------------------------------
# Build helpers


def _resolve_corridor_id(corridor_id: str | None) -> str:
    if corridor_id is not None:
        if not isinstance(corridor_id, str) or not corridor_id:
            raise PackError("corridor_id must be a non-empty string")
        return corridor_id
    from ._common import read_corridor_config

    return os.getenv("VITE_CORRIDOR_ID") or str(
        read_corridor_config().get("id") or "corridor-x"
    )


def _ensure_complete_run(run: Mapping[str, Any]) -> None:
    notes = run.get("notes")
    if isinstance(notes, str) and notes.strip().startswith("{"):
        try:
            parsed = json.loads(notes)
        except ValueError as exc:
            raise PackError(f"run {run.get('id')} notes are invalid JSON") from exc
        if isinstance(parsed, dict) and parsed.get("complete") is False:
            raise PackError(f"run {run.get('id')} is incomplete")


def _detect_synthetic(hospitals: list[Mapping[str, Any]]) -> bool:
    return any(
        "synthetic" in str(hospital.get("source_name") or "").lower()
        for hospital in hospitals
    )


def _route_int_pair(row: Any, name: str) -> tuple[int, int]:
    try:
        seconds = _require_integer_like(row["seconds"], f"{name} seconds")
        metres = _require_integer_like(row["metres"], f"{name} metres")
    except PackValidationError as exc:
        raise PackError(str(exc)) from exc
    return seconds, metres


def _normalise_rules(rules: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "version": rules.get("version"),
        "status": rules.get("status"),
        "approved_by": rules.get("approved_by"),
        "approved_on": rules.get("approved_on"),
        "thresholds": copy.deepcopy(rules.get("thresholds")),
        "triage": copy.deepcopy(rules.get("triage")),
        "destination": copy.deepcopy(rules.get("destination")),
        "required_capabilities": copy.deepcopy(rules.get("required_capabilities")),
    }


def _pack_relative_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT.resolve()).as_posix()
    except ValueError:
        return str(path.resolve())


def _resolve_pack_path(file_path: str, corridor_id: str, version: str, output_dir: Any) -> Path:
    candidate = Path(file_path)
    if candidate.is_absolute():
        return candidate
    root_candidate = ROOT / candidate
    if root_candidate.exists():
        return root_candidate
    if output_dir is not None:
        return Path(output_dir) / corridor_id / f"{version}.json"
    return root_candidate


def _next_version_with_files(
    conn: sqlite3.Connection, corridor_id: str, moment: datetime, pack_dir: Path
) -> str:
    version = next_pack_version(conn, corridor_id, moment)
    prefix = version.rsplit(".", 1)[0]
    highest = int(version.rsplit(".", 1)[1]) - 1
    if pack_dir.exists():
        for item in pack_dir.iterdir():
            if not item.is_file():
                continue
            if item.name.startswith(prefix + ".") and item.name.endswith(".json"):
                middle = item.name[len(prefix) + 1 : -len(".json")]
                if middle.isdigit():
                    highest = max(highest, int(middle))
    return f"{prefix}.{highest + 1}"


def _stage_file(target: Path, data: bytes) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(f".{target.name}.tmp-{secrets.token_hex(8)}")
    with open(temp, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    return temp


def _restore_bytes(target: Path, old_bytes: bytes | None) -> None:
    try:
        if old_bytes is None:
            target.unlink(missing_ok=True)
        else:
            temp = _stage_file(target, old_bytes)
            os.replace(temp, target)
    except OSError:
        pass


def _write_bytes_atomic(target: Path, data: bytes) -> None:
    temp: Path | None = None
    try:
        temp = _stage_file(target, data)
        os.replace(temp, target)
    except OSError as exc:
        if temp is not None:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
        raise PackError(f"cannot write {target}: {exc}") from exc


def compare_candidate_pruning(
    pack: Mapping[str, Any],
    full_candidates: Mapping[str, list[list[Any]]],
    *,
    rules: Mapping[str, Any] | None = None,
    exceptions: list[Mapping[str, Any]] | None = None,
    now: str = "2026-12-16T10:00:00Z",
    colours: tuple[str, ...] = VALID_CATEGORIES,
    periods: tuple[str, ...] = ("day", "night"),
) -> list[dict[str, Any]]:
    """Compare full-matrix selection with the reduced pack for all points.

    Returns a deterministic list of decision differences.  The frozen 3-nearest
    rule is not changed; this report documents any resulting decision drift.
    """
    from .select import select

    exceptions_list = [dict(item) for item in (exceptions or [])]
    differences: list[dict[str, Any]] = []
    pack_view = {
        "hospitals": pack["hospitals"],
        "rules": rules if rules is not None else pack["rules"],
        "speed": pack["speed"],
        "h2h": pack["h2h"],
    }
    for point in pack["points"]:
        point_id = point["id"]
        full_cands = full_candidates.get(point_id)
        if full_cands is None:
            continue
        # select() is pure and never mutates its inputs, so the same point,
        # pack view and normalised exceptions can be reused without deepcopy
        # for each colour/period comparison.
        full_point = dict(point)
        full_point["cands"] = [list(cand) for cand in full_cands]
        reduced_point = point
        for colour in colours:
            for period in periods:
                reduced_entry: Any
                full_entry: Any
                try:
                    reduced_entry = select(
                        colour,
                        reduced_point,
                        pack_view,
                        exceptions_list,
                        now,
                        period,
                    )
                except (PipelineError, ValueError) as exc:
                    reduced_entry = {"error": str(exc)}
                try:
                    full_entry = select(
                        colour,
                        full_point,
                        pack_view,
                        exceptions_list,
                        now,
                        period,
                    )
                except (PipelineError, ValueError) as exc:
                    full_entry = {"error": str(exc)}
                if reduced_entry != full_entry:
                    differences.append(
                        {
                            "point_id": point_id,
                            "colour": colour,
                            "period": period,
                            "reduced": reduced_entry,
                            "full": full_entry,
                        }
                    )
    differences.sort(
        key=lambda d: (d["point_id"], d["colour"], d["period"])
    )
    return differences


def build(
    corridor_id: str | None = None,
    *,
    conn: sqlite3.Connection | str | os.PathLike[str] | None = None,
    run_id: str | None = None,
    version: str | None = None,
    output_dir: str | os.PathLike[str] | None = None,
    rules_path: str | os.PathLike[str] | None = None,
    speeds_path: str | os.PathLike[str] | None = None,
    built_at: datetime | str | None = None,
    now: datetime | str | None = None,
    synthetic: bool | None = None,
    demo: bool | None = None,
    report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build, validate and atomically persist a versioned offline pack.

    The returned dictionary contains the ``pack``, ``manifest``, file paths,
    raw/compressed sizes and a candidate-pruning comparison report.  A new
    version is never written over an existing version or manifest is not
    replaced on failure.

    When ``report`` is provided it is filled with safe observability details
    (versions, sizes, counts, duration, warnings) without changing the return
    contract.
    """
    started_perf = time.perf_counter()
    resolved_corridor = _resolve_corridor_id(corridor_id)
    moment = _require_now(built_at if built_at is not None else now)
    built_at_iso = iso_utc(moment)
    pack_root = Path(output_dir) if output_dir is not None else DEFAULT_PACK_DIR

    with connection_scope(conn, require_exists=True) as con:
        try:
            corridor = load_corridor(con, resolved_corridor)
            points = load_demand_points(con, resolved_corridor)
            validate_demand_points(points, corridor)
            run = resolve_run(con, corridor_id=resolved_corridor, run_id=run_id)
            _ensure_complete_run(run)
            rules_version = run.get("rules_version")
            if not isinstance(rules_version, str) or not rules_version:
                raise PackError(f"run {run['id']} has no rules_version")
            rule_row = con.execute(
                "SELECT version, status, approved_by, approved_on FROM rule_set "
                "WHERE version = ?",
                (rules_version,),
            ).fetchone()
            if rule_row is None:
                raise PackError(
                    f"rule_set row {rules_version!r} is missing; cannot create "
                    "a pack release without the versioned rule set"
                )
            rules = load_rules(con, rules_version, config_path=rules_path)
            rules_obj = _normalise_rules(rules)
            if rule_row["status"] not in ("draft", "approved"):
                raise PackError(f"rule set {rules_version!r} status is not publishable")
            rules_obj["version"] = str(rule_row["version"])
            rules_obj["status"] = str(rule_row["status"])
            rules_obj["approved_by"] = (
                rules.get("approved_by") if rules.get("approved_by") is not None else None
            )
            rules_obj["approved_on"] = (
                rules.get("approved_on") if rules.get("approved_on") is not None else None
            )
            _validate_rules(rules_obj)

            speeds_config = load_speeds_config(speeds_path)
            speed_day = require_positive_number(run.get("speed_day"), "run.speed_day")
            speed_night = require_positive_number(run.get("speed_night"), "run.speed_night")
            speed_obj = {
                "day": speed_day,
                "night": speed_night,
                "night_from": speeds_config["night_from"],
                "night_to": speeds_config["night_to"],
            }
            hospitals = load_hospitals(con, gated=True)
            if not hospitals:
                raise PackError("no checked, sourced hospitals with designations")
        except PackError:
            raise
        except (DataError, ValueError) as exc:
            raise PackError(str(exc)) from exc

        hospital_by_id = {hospital["id"]: hospital for hospital in hospitals}
        osm_date = run.get("osm_date")
        if not isinstance(osm_date, str) or not DATE_RE.match(osm_date):
            raise PackError(f"run {run['id']} has invalid osm_date {osm_date!r}")

        # ---- hospitals ----
        pack_hospitals: dict[str, dict[str, Any]] = {}
        for hospital_id in sorted(hospital_by_id):
            hospital = hospital_by_id[hospital_id]
            source_date = hospital.get("source_retrieved_on") or hospital.get("updated_on")
            if not isinstance(source_date, str) or not DATE_RE.match(source_date):
                raise PackError(f"hospital {hospital_id} has invalid source date")
            phone = (
                hospital.get("phone")
                if hospital.get("phone_verified") and hospital.get("phone")
                else None
            )
            pack_hospitals[hospital_id] = {
                "name": {
                    "en": hospital.get("name_en") or "",
                    "ta": hospital.get("name_ta") or "",
                },
                "lat": float(hospital["lat"]),
                "lon": float(hospital["lon"]),
                "level": int(hospital["level"]),
                "ownership": hospital["ownership"],
                "phone": phone,
                "is_emergency": bool(hospital["is_emergency"]),
                "verification": "designated_not_verified",
                "source": str(hospital.get("source_name") or ""),
                "source_date": source_date,
            }

        # ---- travel rows for this run ----
        point_ids = {point["id"] for point in points}
        travel: dict[tuple[str, str], tuple[int, int]] = {}
        for row in con.execute(
            "SELECT from_id, hospital_id, seconds, metres FROM travel WHERE run_id = ?",
            (str(run["id"]),),
        ).fetchall():
            pid, hid = row["from_id"], row["hospital_id"]
            if pid not in point_ids:
                raise PackError(
                    f"travel row references point {pid!r} outside corridor {resolved_corridor}"
                )
            if hid not in pack_hospitals:
                raise PackError(
                    f"travel row references unknown/gated-out hospital {hid!r}"
                )
            travel[(pid, hid)] = _route_int_pair(row, f"travel {pid}->{hid}")
        h2h_routes: dict[tuple[str, str], tuple[int, int]] = {}
        for row in con.execute(
            "SELECT from_hospital, to_hospital, seconds, metres "
            "FROM hospital_travel WHERE run_id = ?",
            (str(run["id"]),),
        ).fetchall():
            from_id, to_id = row["from_hospital"], row["to_hospital"]
            if from_id not in pack_hospitals or to_id not in pack_hospitals:
                raise PackError(
                    f"hospital_travel row references unknown/gated-out hospital "
                    f"{from_id!r}->{to_id!r}"
                )
            h2h_routes[(from_id, to_id)] = _route_int_pair(
                row, f"hospital_travel {from_id}->{to_id}"
            )

        # Group travel rows by demand point once; the candidate loop used to
        # rescan the whole run matrix for every point.
        travel_by_point: dict[str, list[tuple[str, tuple[int, int]]]] = {}
        for (pid, hid), pair in travel.items():
            travel_by_point.setdefault(pid, []).append((hid, pair))

        # ---- candidate pruning and full-matrix comparison source ----
        full_candidates: dict[str, list[list[Any]]] = {}
        pack_points: list[dict[str, Any]] = []
        for point in sorted(
            points,
            key=lambda p: (float(p["km"]), 0 if p["dir"] == "F" else 1, p["id"]),
        ):
            point_id = point["id"]
            groups: dict[tuple[int, str], list[tuple[int, int, str]]] = {}
            all_entries: list[tuple[int, int, str]] = []
            for hospital_id, (seconds, metres) in travel_by_point.get(point_id, ()):
                hospital = pack_hospitals[hospital_id]
                entry = (seconds, metres, hospital_id)
                all_entries.append(entry)
                group = (int(hospital["level"]), str(hospital["ownership"]))
                groups.setdefault(group, []).append(entry)
            all_entries.sort(key=lambda item: (item[0], item[1], item[2]))
            full_candidates[point_id] = [
                [hid, int(seconds), int(metres)]
                for seconds, metres, hid in all_entries
            ]
            kept: list[tuple[int, int, str]] = []
            for group in sorted(groups, key=lambda g: (g[0], g[1])):
                entries = sorted(groups[group], key=lambda item: (item[0], item[1], item[2]))
                kept.extend(entries[:3])
            kept.sort(key=lambda item: (item[0], item[1], item[2]))
            pack_points.append(
                {
                    "id": point_id,
                    "km": float(point["km"]),
                    "dir": point["dir"],
                    "lat": float(point["lat"]),
                    "lon": float(point["lon"]),
                    "cands": [
                        [hid, int(seconds), int(metres)]
                        for seconds, metres, hid in kept
                    ],
                }
            )

        # ---- required h2h routes ----
        red_rules = rules_obj["destination"]["red"]
        stab_levels = set(red_rules["stabilise_levels"])
        definitive_level = int(red_rules["definitive_level"])
        required_pairs: set[tuple[str, str]] = set()
        for point in pack_points:
            levels = {
                cand[0]: int(pack_hospitals[cand[0]]["level"]) for cand in point["cands"]
            }
            stabs = sorted(h for h, lvl in levels.items() if lvl in stab_levels)
            l1s = sorted(h for h, lvl in levels.items() if lvl == definitive_level)
            for stab_id in stabs:
                for l1_id in l1s:
                    if stab_id != l1_id:
                        required_pairs.add((stab_id, l1_id))
        h2h_obj: dict[str, dict[str, list[int]]] = {}
        missing_pairs: list[str] = []
        for stab_id, l1_id in sorted(required_pairs):
            route = h2h_routes.get((stab_id, l1_id))
            if route is None:
                missing_pairs.append(f"{stab_id}->{l1_id}")
                continue
            h2h_obj.setdefault(stab_id, {})[l1_id] = [int(route[0]), int(route[1])]
        if missing_pairs:
            raise PackError(
                "missing required hospital-to-hospital routes for pack: "
                + ", ".join(missing_pairs)
            )

        if demo is None:
            demo_value = rules_obj["status"] != "approved"
        else:
            if not isinstance(demo, bool):
                raise PackError("demo must be a boolean or None")
            demo_value = demo
        if demo_value is False and rules_obj["status"] != "approved":
            raise PackError("refusing non-demo pack while the rule set is unapproved")
        if synthetic is None:
            synthetic_value = _detect_synthetic(hospitals)
        else:
            if not isinstance(synthetic, bool):
                raise PackError("synthetic must be a boolean or None")
            synthetic_value = synthetic

        # ---- version and collision checks ----
        pack_dir = pack_root / resolved_corridor
        if version is None:
            version = _next_version_with_files(con, resolved_corridor, moment, pack_dir)
        else:
            if not isinstance(version, str) or not PACK_VERSION_RE.match(version):
                raise PackVersionError("version must match YYYY.MM.N")
            if pack_dir.joinpath(f"{version}.json").exists():
                raise PackVersionError(f"pack version file already exists: {version}")
            existing_release = con.execute(
                "SELECT 1 FROM pack_release WHERE corridor_id = ? AND version = ?",
                (resolved_corridor, version),
            ).fetchone()
            if existing_release is not None:
                raise PackVersionError(
                    f"pack version already exists for {resolved_corridor}: {version}"
                )

        pack_obj: dict[str, Any] = {
            "pack_id": resolved_corridor,
            "version": version,
            "demo": demo_value,
            "synthetic": synthetic_value,
            "built_at": built_at_iso,
            "osm_date": osm_date,
            "rules_version": rules_version,
            "corridor": {
                "id": corridor["id"],
                "name": corridor["name"],
                "highway": corridor["highway"],
                "km_min": corridor["km_min"],
                "km_max": corridor["km_max"],
                "dir_labels": copy.deepcopy(corridor["dir_labels"]),
            },
            "rules": rules_obj,
            "speed": speed_obj,
            "hospitals": pack_hospitals,
            "points": pack_points,
            "h2h": h2h_obj,
        }
        raw_bytes = _serialise_pack(pack_obj)
        size_bytes = len(raw_bytes)
        manifest = {
            "pack_id": resolved_corridor,
            "version": version,
            "sha256": _sha256(raw_bytes),
            "size_bytes": size_bytes,
            "built_at": built_at_iso,
            "demo": demo_value,
            "rules_version": rules_version,
            "pack_url": f"/v1/packs/{resolved_corridor}/{version}",
        }
        # Validate before writing anything (also checks raw + compressed budget).
        validate(pack_obj, manifest, conn=con)
        compact_bytes = _serialise_pack(pack_obj)
        if _sha256(compact_bytes) != manifest["sha256"] or len(compact_bytes) != size_bytes:
            raise PackValidationError("pack serialization is not deterministic")

        active_exceptions = [dict(row) for row in con.execute(
            "SELECT id, hospital_id, capability, from_ts, until_ts, note "
            "FROM exception ORDER BY id"
        ).fetchall()]
        pruning_differences = compare_candidate_pruning(
            pack_obj,
            full_candidates,
            rules=rules_obj,
            exceptions=active_exceptions,
            now=iso_utc(moment),
        )

        pack_path = pack_dir / f"{version}.json"
        manifest_path = pack_dir / "manifest.json"
        current_row = con.execute(
            "SELECT id FROM pack_release WHERE corridor_id = ? AND is_current = 1",
            (resolved_corridor,),
        ).fetchone()
        make_current = current_row is None
        manifest_bytes = _serialise_manifest(manifest)
        old_manifest = manifest_path.read_bytes() if manifest_path.exists() else None
        file_path_value = _pack_relative_path(pack_path)

        temp_pack: Path | None = None
        temp_manifest: Path | None = None
        installed_pack = False
        installed_manifest = False
        try:
            temp_pack = _stage_file(pack_path, raw_bytes)
            if make_current:
                temp_manifest = _stage_file(manifest_path, manifest_bytes)
            with con:
                con.execute(
                    "INSERT INTO pack_release (corridor_id, version, sha256, "
                    "size_bytes, demo, rules_version, run_id, built_at, file_path, "
                    "is_current, published_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        resolved_corridor,
                        version,
                        manifest["sha256"],
                        size_bytes,
                        1 if demo_value else 0,
                        rules_version,
                        str(run["id"]),
                        built_at_iso,
                        file_path_value,
                        1 if make_current else 0,
                        built_at_iso if make_current else None,
                    ),
                )
                os.replace(temp_pack, pack_path)
                temp_pack = None
                installed_pack = True
                if make_current and temp_manifest is not None:
                    os.replace(temp_manifest, manifest_path)
                    temp_manifest = None
                    installed_manifest = True
        except (sqlite3.Error, OSError, PackError) as exc:
            for leftover in (temp_pack, temp_manifest):
                if leftover is not None:
                    try:
                        leftover.unlink(missing_ok=True)
                    except OSError:
                        pass
            if installed_pack and pack_path.exists():
                try:
                    pack_path.unlink(missing_ok=True)
                except OSError:
                    pass
            if installed_manifest:
                _restore_bytes(manifest_path, old_manifest)
            if isinstance(exc, PackError):
                raise
            raise PackError(f"cannot finalise pack release {version}: {exc}") from exc

        compressed_size = len(gzip.compress(raw_bytes, mtime=0))
        if report is not None:
            warnings: list[str] = []
            if pruning_differences:
                warnings.append(
                    f"{len(pruning_differences)} candidate pruning difference(s) detected"
                )
            if demo_value and rules_obj["status"] != "approved":
                warnings.append(
                    "demo pack built with unapproved rules; non-demo publication blocked"
                )
            if speed_day == 1.0 and speed_night == 1.0:
                warnings.append(
                    "day/night speed multipliers are placeholder values (1.0); "
                    "calibration is pending M1 road-leg data"
                )
            report.update(
                {
                    "corridor_id": resolved_corridor,
                    "run_id": str(run["id"]),
                    "version": version,
                    "rules_version": rules_version,
                    "osm_date": osm_date,
                    "demo": demo_value,
                    "synthetic": synthetic_value,
                    "speed_day": speed_day,
                    "speed_night": speed_night,
                    "sha256": manifest["sha256"],
                    "size_bytes": size_bytes,
                    "compressed_size_bytes": compressed_size,
                    "is_current": make_current,
                    "pruning_difference_count": len(pruning_differences),
                    "duration_ms": round(
                        (time.perf_counter() - started_perf) * 1000.0, 3
                    ),
                    "validation_failures": 0,
                    "warnings": warnings,
                }
            )
        return {
            "pack": pack_obj,
            "manifest": manifest,
            "pack_path": str(pack_path),
            "manifest_path": str(manifest_path),
            "sha256": manifest["sha256"],
            "size_bytes": size_bytes,
            "compressed_size_bytes": compressed_size,
            "version": version,
            "is_current": make_current,
            "pruning": {
                "kept_per_group": 3,
                "difference_count": len(pruning_differences),
                "differences": pruning_differences,
            },
        }


# ---------------------------------------------------------------------------
# Publish / rollback helpers (M3 owns auth/routes/audit/serving)


def _load_release(
    conn: sqlite3.Connection, corridor_id: str, version: str
) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM pack_release WHERE corridor_id = ? AND version = ?",
        (corridor_id, version),
    ).fetchone()
    if row is None:
        raise PackError(f"pack release not found: {corridor_id} {version}")
    return row


def _validate_release_artifact(
    conn: sqlite3.Connection,
    row: Mapping[str, Any],
    *,
    corridor_id: str,
    version: str,
    output_dir: Any,
) -> tuple[dict[str, Any], bytes, dict[str, Any], Path]:
    pack_path = _resolve_pack_path(
        str(row["file_path"]), corridor_id, version, output_dir
    )
    if not pack_path.exists():
        raise PackValidationError(f"pack artifact is missing: {pack_path}")
    try:
        raw_bytes = pack_path.read_bytes()
    except OSError as exc:
        raise PackValidationError(f"cannot read pack artifact: {exc}") from exc
    expected_manifest = {
        "pack_id": corridor_id,
        "version": version,
        "sha256": str(row["sha256"]),
        "size_bytes": int(row["size_bytes"]),
        "built_at": str(row["built_at"]),
        "demo": bool(row["demo"]),
        "rules_version": str(row["rules_version"]),
        "pack_url": f"/v1/packs/{corridor_id}/{version}",
    }
    validate(pack_path, expected_manifest)
    try:
        pack_obj = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise PackValidationError(f"pack artifact is not valid JSON: {exc}") from exc
    manifest = {
        "pack_id": corridor_id,
        "version": version,
        "sha256": _sha256(raw_bytes),
        "size_bytes": len(raw_bytes),
        "built_at": pack_obj["built_at"],
        "demo": bool(pack_obj["demo"]),
        "rules_version": pack_obj["rules_version"],
        "pack_url": f"/v1/packs/{corridor_id}/{version}",
    }
    # Also require the stored metadata to agree with the artifact itself.
    if (
        manifest["sha256"] != expected_manifest["sha256"]
        or manifest["size_bytes"] != expected_manifest["size_bytes"]
        or manifest["built_at"] != expected_manifest["built_at"]
        or manifest["demo"] != expected_manifest["demo"]
        or manifest["rules_version"] != expected_manifest["rules_version"]
    ):
        raise PackValidationError("pack_release metadata does not match artifact")
    return pack_obj, raw_bytes, manifest, pack_path


def _switch_current(
    conn: sqlite3.Connection,
    *,
    corridor_id: str,
    version: str,
    manifest: Mapping[str, Any],
    pack_path: Path,
    now_iso: str,
    require_approved: bool,
) -> dict[str, Any]:
    if require_approved and manifest["demo"] is False:
        rules_row = conn.execute(
            "SELECT status FROM rule_set WHERE version = ?",
            (manifest["rules_version"],),
        ).fetchone()
        if rules_row is None or rules_row["status"] != "approved":
            raise PackError("refusing to publish a non-demo pack with draft rules")
    manifest_path = pack_path.parent / "manifest.json"
    manifest_bytes = _serialise_manifest(manifest)
    old_manifest = manifest_path.read_bytes() if manifest_path.exists() else None
    temp_manifest: Path | None = None
    installed = False
    try:
        temp_manifest = _stage_file(manifest_path, manifest_bytes)
        with conn:
            conn.execute(
                "UPDATE pack_release SET is_current = 0 WHERE corridor_id = ?",
                (corridor_id,),
            )
            updated = conn.execute(
                "UPDATE pack_release SET is_current = 1, published_at = ? "
                "WHERE corridor_id = ? AND version = ?",
                (now_iso, corridor_id, version),
            ).rowcount
            if updated != 1:
                raise PackError(f"pack release not found: {corridor_id} {version}")
            os.replace(temp_manifest, manifest_path)
            temp_manifest = None
            installed = True
    except (sqlite3.Error, OSError, PackError) as exc:
        if temp_manifest is not None:
            try:
                temp_manifest.unlink(missing_ok=True)
            except OSError:
                pass
        if installed:
            _restore_bytes(manifest_path, old_manifest)
        if isinstance(exc, PackError):
            raise
        raise PackError(f"cannot update pack release pointer: {exc}") from exc
    return dict(manifest)


def publish(
    corridor_id: str,
    version: str,
    *,
    conn: sqlite3.Connection | str | os.PathLike[str] | None = None,
    output_dir: str | os.PathLike[str] | None = None,
    now: datetime | str | None = None,
    report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate an existing release and make it the current pack.

    Refuses non-demo packs while the rule set is not approved, and refuses
    hash/size mismatches or missing artifacts.  Writes ``manifest.json``
    atomically alongside the pack.  When ``report`` is provided it is filled
    with safe observability details.
    """
    started_perf = time.perf_counter()
    if not isinstance(corridor_id, str) or not corridor_id:
        raise PackError("corridor_id must be a non-empty string")
    if not isinstance(version, str) or not PACK_VERSION_RE.match(version):
        raise PackError("version must match YYYY.MM.N")
    moment = _require_now(now)
    with connection_scope(conn, require_exists=True) as con:
        row = _load_release(con, corridor_id, version)
        pack_obj, _raw, manifest, pack_path = _validate_release_artifact(
            con,
            row,
            corridor_id=corridor_id,
            version=version,
            output_dir=output_dir,
        )
        if pack_obj["demo"] is False and pack_obj["rules"]["status"] != "approved":
            raise PackError("refusing to publish a non-demo pack with draft rules")
        switched = _switch_current(
            con,
            corridor_id=corridor_id,
            version=version,
            manifest=manifest,
            pack_path=pack_path,
            now_iso=iso_utc(moment),
            require_approved=True,
        )
    if report is not None:
        warnings: list[str] = []
        if manifest.get("demo"):
            warnings.append(
                "demo pack published; non-demo release still requires approved rules"
            )
        report.update(
            {
                "corridor_id": corridor_id,
                "version": switched["version"],
                "rules_version": switched["rules_version"],
                "demo": switched["demo"],
                "sha256": switched["sha256"],
                "size_bytes": switched["size_bytes"],
                "duration_ms": round(
                    (time.perf_counter() - started_perf) * 1000.0, 3
                ),
                "validation_failures": 0,
                "warnings": warnings,
            }
        )
    return switched


def rollback(
    corridor_id: str,
    to_version: str,
    *,
    conn: sqlite3.Connection | str | os.PathLike[str] | None = None,
    output_dir: str | os.PathLike[str] | None = None,
    now: datetime | str | None = None,
    report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Make an existing, validated release current again and restore manifest.

    When ``report`` is provided it is filled with safe observability details.
    """
    started_perf = time.perf_counter()
    if not isinstance(corridor_id, str) or not corridor_id:
        raise PackError("corridor_id must be a non-empty string")
    if not isinstance(to_version, str) or not PACK_VERSION_RE.match(to_version):
        raise PackError("to_version must match YYYY.MM.N")
    moment = _require_now(now)
    with connection_scope(conn, require_exists=True) as con:
        row = _load_release(con, corridor_id, to_version)
        _pack_obj, _raw, manifest, pack_path = _validate_release_artifact(
            con,
            row,
            corridor_id=corridor_id,
            version=to_version,
            output_dir=output_dir,
        )
        switched = _switch_current(
            con,
            corridor_id=corridor_id,
            version=to_version,
            manifest=manifest,
            pack_path=pack_path,
            now_iso=iso_utc(moment),
            require_approved=True,
        )
    if report is not None:
        report.update(
            {
                "corridor_id": corridor_id,
                "version": switched["version"],
                "rules_version": switched["rules_version"],
                "demo": switched["demo"],
                "sha256": switched["sha256"],
                "size_bytes": switched["size_bytes"],
                "duration_ms": round(
                    (time.perf_counter() - started_perf) * 1000.0, 3
                ),
                "validation_failures": 0,
                "warnings": [],
            }
        )
    return switched


def main() -> int:  # pragma: no cover - thin CLI entry point
    from .cli import main as cli_main

    return cli_main(["pack"])
