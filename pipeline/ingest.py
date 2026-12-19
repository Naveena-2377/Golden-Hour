"""M1 ingest: sources, curated hospital/designation records and draft rule set.

The curated CSV files are draft data: M1 never upgrades ``coords_checked`` or
``phone_verified`` to verified. Human map checks and phone verification happen
outside this module and are preserved on re-ingest.

Entry points:
    python -m pipeline ingest
    load_sources(), load_hospitals(), load_designations(), match_hospitals(),
    review_queue(), upsert_* helpers, ensure_rule_set()
"""

from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
from collections.abc import Iterable, Mapping
from contextlib import contextmanager
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import yaml

from ._common import (
    DEFAULT_DB_URL,
    DEFAULT_RULES_PATH,
    ROOT,
    DataError,
    connection_scope,
    haversine_m,
    parse_sqlite_url,
    validate_lat_lon,
)

DEFAULT_RAW_MANIFEST = ROOT / "data" / "raw" / "manifest.json"
DEFAULT_HOSPITALS_CSV = ROOT / "data" / "curated" / "hospitals.csv"
DEFAULT_DESIGNATIONS_CSV = ROOT / "data" / "curated" / "designations.csv"
SCHEMA_PATH = ROOT / "db" / "schema.sql"

HOSPITAL_COLUMNS = (
    "id",
    "name_en",
    "name_ta",
    "lat",
    "lon",
    "address",
    "ownership",
    "phone",
    "phone_verified",
    "is_emergency",
    "coords_checked",
    "source",
    "source_date",
)
DESIGNATION_COLUMNS = (
    "hospital_id",
    "scheme",
    "level",
    "order_ref",
    "effective_on",
    "source",
)
HOSPITAL_ID_RE = re.compile(r"^H\d{3}$")
VALID_OWNERSHIPS = ("gov", "private")
VALID_SCHEMES = ("TAEI", "NK48")
VALID_LEVELS = (1, 2, 3)


@contextmanager
def open_database(target: str | os.PathLike[str] | None = None):
    """Yield a configured SQLite connection, bootstrapping the schema if needed."""
    raw = target if target is not None else os.getenv("DATABASE_URL", DEFAULT_DB_URL)
    parse_sqlite_url(raw)  # fail clearly on unsupported URLs before connecting
    with connection_scope(raw, require_exists=False) as conn:
        has_schema = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='hospital'"
        ).fetchone()
        if has_schema is None:
            conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        yield conn


def _clean(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _optional(value: Any) -> str | None:
    text = _clean(value)
    if text == "" or text.lower() == "nan":
        return None
    return text


def _parse_flag(value: Any, name: str) -> int:
    text = _clean(value)
    if text not in ("0", "1"):
        raise DataError(f"{name} must be 0 or 1, got {value!r}")
    return int(text)


def _parse_date(value: Any, name: str, *, required: bool = True) -> str | None:
    text = _optional(value)
    if text is None:
        if required:
            raise DataError(f"{name} is required")
        return None
    try:
        date.fromisoformat(text)
    except ValueError as exc:
        raise DataError(f"{name} must be YYYY-MM-DD, got {text!r}") from exc
    return text


def _validate_table_header(fieldnames: list[str] | None, expected: tuple[str, ...], path: Path) -> None:
    if fieldnames is None:
        raise DataError(f"{path} has no CSV header")
    if tuple(fieldnames) != expected:
        raise DataError(
            f"{path} columns must be exactly {list(expected)}, got {fieldnames}"
        )


def load_sources(manifest_path: str | os.PathLike[str] | None = None) -> list[dict[str, Any]]:
    """Load provenance sources from the raw manifest for the ``source`` table."""
    path = Path(manifest_path) if manifest_path is not None else DEFAULT_RAW_MANIFEST
    if not path.exists():
        raise DataError(f"raw source manifest not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DataError(f"cannot read raw source manifest {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise DataError("raw source manifest must be a JSON object")
    default_retrieved = data.get("retrieval_date")
    sources: list[dict[str, Any]] = []
    seen: set[int] = set()
    for section in ("documents", "curated_sources"):
        entries = data.get(section, [])
        if not isinstance(entries, list):
            raise DataError(f"manifest {section} must be a list")
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict):
                raise DataError(f"manifest {section}[{index}] must be an object")
            source_id = entry.get("source_id")
            if isinstance(source_id, bool) or not isinstance(source_id, int) or source_id <= 0:
                raise DataError(f"manifest {section}[{index}] has invalid source_id")
            if source_id in seen:
                raise DataError(f"duplicate source_id in manifest: {source_id}")
            seen.add(source_id)
            if section == "documents":
                name = entry.get("db_source_name") or entry.get("title")
                url = entry.get("source_url")
                retrieved = entry.get("retrieved_on") or default_retrieved
            else:
                name = entry.get("name")
                url = entry.get("url")
                retrieved = entry.get("retrieved_on") or default_retrieved
            if not isinstance(name, str) or not name.strip():
                raise DataError(f"manifest {section}[{index}] has empty source name")
            if url is not None and not isinstance(url, str):
                raise DataError(f"manifest {section}[{index}] url must be string or null")
            retrieved_text = _parse_date(retrieved, f"manifest source {source_id} retrieved_on")
            sources.append(
                {
                    "id": source_id,
                    "name": name.strip(),
                    "url": url,
                    "retrieved_on": retrieved_text,
                    "key": entry.get("key"),
                    "section": section,
                }
            )
    if not sources:
        raise DataError(f"raw source manifest {path} has no sources")
    sources.sort(key=lambda item: item["id"])
    return sources


def load_hospitals(path: str | os.PathLike[str] | None = None) -> list[dict[str, Any]]:
    """Load and validate the curated draft hospitals CSV."""
    csv_path = Path(path) if path is not None else DEFAULT_HOSPITALS_CSV
    if not csv_path.exists():
        raise DataError(f"hospitals CSV not found: {csv_path}")
    hospitals: list[dict[str, Any]] = []
    seen: set[str] = set()
    with csv_path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        _validate_table_header(reader.fieldnames, HOSPITAL_COLUMNS, csv_path)
        for line_no, raw in enumerate(reader, start=2):
            if None in raw:
                raise DataError(f"{csv_path}:{line_no} has extra columns")
            hospital_id = _clean(raw.get("id"))
            if not HOSPITAL_ID_RE.match(hospital_id):
                raise DataError(
                    f"{csv_path}:{line_no} id must look like H001, got {hospital_id!r}"
                )
            if hospital_id in seen:
                raise DataError(f"{csv_path}:{line_no} duplicate hospital id {hospital_id}")
            seen.add(hospital_id)
            name_en = _clean(raw.get("name_en"))
            if not name_en:
                raise DataError(f"{csv_path}:{line_no} {hospital_id} name_en is empty")
            ownership = _clean(raw.get("ownership"))
            if ownership not in VALID_OWNERSHIPS:
                raise DataError(
                    f"{csv_path}:{line_no} {hospital_id} unknown ownership {ownership!r}"
                )
            try:
                lat_value = float(_clean(raw.get("lat")))
                lon_value = float(_clean(raw.get("lon")))
            except ValueError as exc:
                raise DataError(
                    f"{csv_path}:{line_no} {hospital_id} has non-numeric coordinates"
                ) from exc
            lat, lon = validate_lat_lon(lat_value, lon_value, f"{hospital_id} coordinate")
            # Keep in step with the DB schema region checks.
            if not (7.0 <= lat <= 14.0 and 76.0 <= lon <= 81.0):
                raise DataError(
                    f"{csv_path}:{line_no} {hospital_id} coordinates outside Tamil Nadu bounds"
                )
            phone = _optional(raw.get("phone"))
            phone_verified = _parse_flag(raw.get("phone_verified"), f"{hospital_id}.phone_verified")
            if phone_verified == 1 and phone is None:
                raise DataError(
                    f"{csv_path}:{line_no} {hospital_id} phone_verified=1 requires a phone"
                )
            if phone is not None and phone_verified != 1:
                raise DataError(
                    f"{csv_path}:{line_no} {hospital_id} stores an unverified phone; "
                    "leave phone blank until verified"
                )
            source_text = _optional(raw.get("source"))
            if source_text is None:
                raise DataError(f"{csv_path}:{line_no} {hospital_id} source is required")
            source_date = _parse_date(
                raw.get("source_date"), f"{csv_path}:{line_no} {hospital_id}.source_date"
            )
            hospitals.append(
                {
                    "id": hospital_id,
                    "name_en": name_en,
                    "name_ta": _optional(raw.get("name_ta")),
                    "lat": lat,
                    "lon": lon,
                    "address": _optional(raw.get("address")),
                    "ownership": ownership,
                    "phone": phone,
                    "phone_verified": phone_verified,
                    "is_emergency": _parse_flag(
                        raw.get("is_emergency"), f"{hospital_id}.is_emergency"
                    ),
                    "coords_checked": _parse_flag(
                        raw.get("coords_checked"), f"{hospital_id}.coords_checked"
                    ),
                    "source": source_text,
                    "source_date": source_date,
                }
            )
    if not hospitals:
        raise DataError(f"hospitals CSV has no rows: {csv_path}")
    return hospitals


def load_designations(
    path: str | os.PathLike[str] | None = None,
    *,
    hospital_ids: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Load and validate the curated draft designations CSV."""
    csv_path = Path(path) if path is not None else DEFAULT_DESIGNATIONS_CSV
    if not csv_path.exists():
        raise DataError(f"designations CSV not found: {csv_path}")
    allowed = set(hospital_ids) if hospital_ids is not None else None
    designations: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    with csv_path.open("r", newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        _validate_table_header(reader.fieldnames, DESIGNATION_COLUMNS, csv_path)
        for line_no, raw in enumerate(reader, start=2):
            if None in raw:
                raise DataError(f"{csv_path}:{line_no} has extra columns")
            hospital_id = _clean(raw.get("hospital_id"))
            if not HOSPITAL_ID_RE.match(hospital_id):
                raise DataError(
                    f"{csv_path}:{line_no} invalid hospital_id {hospital_id!r}"
                )
            if allowed is not None and hospital_id not in allowed:
                raise DataError(
                    f"{csv_path}:{line_no} designation references unknown hospital "
                    f"{hospital_id}"
                )
            scheme = _clean(raw.get("scheme"))
            if scheme not in VALID_SCHEMES:
                raise DataError(f"{csv_path}:{line_no} invalid scheme {scheme!r}")
            level_text = _clean(raw.get("level"))
            if level_text not in ("1", "2", "3"):
                raise DataError(
                    f"{csv_path}:{line_no} level must be 1, 2 or 3, got {level_text!r}"
                )
            level = int(level_text)
            key = (hospital_id, scheme)
            if key in seen:
                raise DataError(
                    f"{csv_path}:{line_no} duplicate designation for {hospital_id}/{scheme}"
                )
            seen.add(key)
            source_text = _optional(raw.get("source"))
            if source_text is None:
                raise DataError(f"{csv_path}:{line_no} designation source is required")
            designations.append(
                {
                    "hospital_id": hospital_id,
                    "scheme": scheme,
                    "level": level,
                    "order_ref": _optional(raw.get("order_ref")),
                    "effective_on": _parse_date(
                        raw.get("effective_on"),
                        f"{csv_path}:{line_no} effective_on",
                        required=False,
                    ),
                    "source": source_text,
                }
            )
    return designations


def upsert_sources(conn: sqlite3.Connection, sources: Iterable[Mapping[str, Any]]) -> int:
    count = 0
    for source in sources:
        source_id = source["id"]
        name = _clean(source.get("name"))
        if not name:
            raise DataError(f"source {source_id} has an empty name")
        retrieved_on = _parse_date(
            source.get("retrieved_on"), f"source {source_id} retrieved_on"
        )
        conn.execute(
            """
            INSERT INTO source (id, name, url, retrieved_on)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                url = excluded.url,
                retrieved_on = excluded.retrieved_on
            """,
            (int(source_id), name, source.get("url"), retrieved_on),
        )
        count += 1
    return count


def upsert_hospitals(
    conn: sqlite3.Connection,
    hospitals: Iterable[Mapping[str, Any]],
    source_id: int,
) -> int:
    """Upsert draft hospital rows without downgrading verified human checks."""
    count = 0
    for hospital in hospitals:
        conn.execute(
            """
            INSERT INTO hospital (
                id, name_en, name_ta, lat, lon, address, ownership, phone,
                phone_verified, is_emergency, coords_checked, source_id, updated_on
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name_en = excluded.name_en,
                name_ta = excluded.name_ta,
                lat = excluded.lat,
                lon = excluded.lon,
                address = excluded.address,
                ownership = excluded.ownership,
                phone = CASE
                    WHEN hospital.phone_verified = 1 AND excluded.phone_verified = 0
                    THEN hospital.phone ELSE excluded.phone END,
                phone_verified = CASE
                    WHEN hospital.phone_verified = 1 THEN 1 ELSE excluded.phone_verified END,
                is_emergency = excluded.is_emergency,
                coords_checked = CASE
                    WHEN hospital.coords_checked = 1 THEN 1 ELSE excluded.coords_checked END,
                source_id = excluded.source_id,
                updated_on = excluded.updated_on
            """,
            (
                hospital["id"],
                hospital["name_en"],
                hospital.get("name_ta"),
                float(hospital["lat"]),
                float(hospital["lon"]),
                hospital.get("address"),
                hospital["ownership"],
                hospital.get("phone"),
                int(hospital.get("phone_verified", 0)),
                int(hospital.get("is_emergency", 1)),
                int(hospital.get("coords_checked", 0)),
                int(source_id),
                hospital["source_date"],
            ),
        )
        count += 1
    return count


def upsert_designations(
    conn: sqlite3.Connection,
    designations: Iterable[Mapping[str, Any]],
    source_id: int,
) -> int:
    count = 0
    for designation in designations:
        conn.execute(
            """
            INSERT INTO designation (
                hospital_id, scheme, level, order_ref, effective_on, source_id
            ) VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(hospital_id, scheme) DO UPDATE SET
                level = excluded.level,
                order_ref = excluded.order_ref,
                effective_on = excluded.effective_on,
                source_id = excluded.source_id
            """,
            (
                designation["hospital_id"],
                designation["scheme"],
                int(designation["level"]),
                designation.get("order_ref"),
                designation.get("effective_on"),
                int(source_id),
            ),
        )
        count += 1
    return count


def ensure_rule_set(
    conn: sqlite3.Connection,
    rules_path: str | os.PathLike[str] | None = None,
    *,
    version: str | None = None,
) -> str:
    """Insert/refresh the draft ``0.1-demo`` rule set; never alter approved rows.

    Returns ``inserted``, ``updated`` or ``preserved`` (for non-draft rows).
    """
    path = Path(rules_path) if rules_path is not None else DEFAULT_RULES_PATH
    if not path.exists():
        raise DataError(f"rules configuration not found: {path}")
    try:
        rules = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise DataError(f"cannot read rules configuration {path}: {exc}") from exc
    if not isinstance(rules, dict):
        raise DataError(f"rules configuration {path} must be a YAML mapping")
    rules_version = version if version is not None else rules.get("version")
    if not isinstance(rules_version, str) or not rules_version.strip():
        raise DataError("rules configuration has no version")
    rules_version = rules_version.strip()
    body = dict(rules)
    body["version"] = rules_version
    body_text = json.dumps(body, ensure_ascii=False, sort_keys=True)
    row = conn.execute(
        "SELECT status FROM rule_set WHERE version = ?", (rules_version,)
    ).fetchone()
    if row is None:
        conn.execute(
            """
            INSERT INTO rule_set (version, body, status, approved_by, approved_on)
            VALUES (?, ?, 'draft', NULL, NULL)
            """,
            (rules_version, body_text),
        )
        return "inserted"
    if row["status"] == "draft":
        conn.execute(
            "UPDATE rule_set SET body = ? WHERE version = ? AND status = 'draft'",
            (body_text, rules_version),
        )
        return "updated"
    return "preserved"


def _normalise_name(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", " ", str(name).lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def name_similarity(first: str, second: str) -> float:
    """Return a deterministic 0..1 similarity between two facility names."""
    left = _normalise_name(first)
    right = _normalise_name(second)
    if not left or not right:
        return 0.0
    sequence = SequenceMatcher(None, left, right).ratio()
    left_tokens = set(left.split())
    right_tokens = set(right.split())
    union = left_tokens | right_tokens
    jaccard = len(left_tokens & right_tokens) / len(union) if union else 0.0
    return round(max(sequence, jaccard), 4)


def _load_db_hospitals(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, name_en, lat, lon FROM hospital ORDER BY id"
    ).fetchall()
    return [
        {
            "id": row["id"],
            "name_en": row["name_en"],
            "lat": float(row["lat"]),
            "lon": float(row["lon"]),
        }
        for row in rows
    ]


def match_hospitals(
    conn: sqlite3.Connection,
    hospitals: Iterable[Mapping[str, Any]] | None = None,
    *,
    max_distance_m: float = 2000.0,
    min_name_similarity: float = 0.72,
) -> list[dict[str, Any]]:
    """Find possible duplicate/alias hospitals using name similarity + distance.

    Returns candidate pairs for human review; it never merges or edits rows.
    When ``hospitals`` is provided, those records are compared against existing
    database rows with different ids and against each other; otherwise all
    database hospital pairs are compared.
    """
    if max_distance_m < 0:
        raise DataError("max_distance_m must be non-negative")
    if not 0.0 <= min_name_similarity <= 1.0:
        raise DataError("min_name_similarity must be between 0 and 1")
    existing = _load_db_hospitals(conn)
    incoming = (
        [
            {
                "id": str(item["id"]),
                "name_en": str(item["name_en"]),
                "lat": float(item["lat"]),
                "lon": float(item["lon"]),
            }
            for item in hospitals
        ]
        if hospitals is not None
        else None
    )
    pairs: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []
    if incoming is None:
        for index, first in enumerate(existing):
            for second in existing[index + 1 :]:
                pairs.append((first, second))
    else:
        for first in incoming:
            for second in existing:
                if first["id"] != second["id"]:
                    pairs.append((first, second))
        for index, first in enumerate(incoming):
            for second in incoming[index + 1 :]:
                pairs.append((first, second))
    matches: list[dict[str, Any]] = []
    for first, second in pairs:
        distance = haversine_m(
            float(first["lon"]), float(first["lat"]),
            float(second["lon"]), float(second["lat"]),
        )
        similarity = name_similarity(str(first["name_en"]), str(second["name_en"]))
        if distance <= max_distance_m and similarity >= min_name_similarity:
            matches.append(
                {
                    "a_id": first["id"],
                    "a_name": first["name_en"],
                    "b_id": second["id"],
                    "b_name": second["name_en"],
                    "distance_m": round(distance, 1),
                    "name_similarity": similarity,
                }
            )
    matches.sort(
        key=lambda item: (
            -item["name_similarity"],
            item["distance_m"],
            item["a_id"],
            item["b_id"],
        )
    )
    return matches


def review_queue(
    conn: sqlite3.Connection,
    *,
    max_distance_m: float = 2000.0,
    min_name_similarity: float = 0.72,
) -> list[dict[str, Any]]:
    """Return hospitals needing human data checks (unverified fields/duplicates)."""
    rows = conn.execute(
        """
        SELECT h.id, h.name_en, h.name_ta, h.coords_checked, h.phone,
               h.phone_verified, h.source_id,
               (SELECT COUNT(*) FROM designation d WHERE d.hospital_id = h.id) AS designations
        FROM hospital h ORDER BY h.id
        """
    ).fetchall()
    matches = match_hospitals(
        conn, max_distance_m=max_distance_m, min_name_similarity=min_name_similarity
    )
    by_hospital: dict[str, list[dict[str, Any]]] = {}
    for match in matches:
        for own, other in (("a_id", "b_id"), ("b_id", "a_id")):
            by_hospital.setdefault(match[own], []).append(
                {
                    "other_id": match[other],
                    "distance_m": match["distance_m"],
                    "name_similarity": match["name_similarity"],
                }
            )
    queue: list[dict[str, Any]] = []
    for row in rows:
        reasons: list[str] = []
        if not row["coords_checked"]:
            reasons.append("coords_unchecked")
        if not row["phone_verified"]:
            reasons.append("phone_unverified")
        if not row["name_ta"]:
            reasons.append("name_ta_missing")
        if row["source_id"] is None:
            reasons.append("no_source")
        if not row["designations"]:
            reasons.append("no_designation")
        if row["id"] in by_hospital:
            reasons.append("possible_duplicate")
        if reasons:
            queue.append(
                {
                    "hospital_id": row["id"],
                    "name_en": row["name_en"],
                    "reasons": reasons,
                    "possible_matches": by_hospital.get(row["id"], []),
                }
            )
    return queue


def main() -> int:
    sources = load_sources()
    hospitals = load_hospitals()
    designations = load_designations(hospital_ids={item["id"] for item in hospitals})
    curated_source_id = next(
        (item["id"] for item in sources if item.get("key") == "curated_draft"), None
    )
    if curated_source_id is None:
        raise DataError("manifest has no curated_draft source entry")
    with open_database() as conn:
        with conn:
            upsert_sources(conn, sources)
            upsert_hospitals(conn, hospitals, curated_source_id)
            upsert_designations(conn, designations, curated_source_id)
            rule_state = ensure_rule_set(conn)
        matches = match_hospitals(conn)
        queue = review_queue(conn)
    print(
        "ingest: "
        f"sources={len(sources)} hospitals={len(hospitals)} "
        f"designations={len(designations)} rule_set=0.1-demo({rule_state}) "
        f"possible_duplicate_pairs={len(matches)} review_queue={len(queue)}"
    )
    return 0
