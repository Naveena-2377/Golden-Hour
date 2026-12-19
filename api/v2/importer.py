"""Release importer: verify, validate and atomically activate one dataset release. Owner: M2.

Input: a release directory with manifest.json (domain datasetManifest) and tamil_nadu_hospitals.json
(contracts/v2/dataset.schema.json). Every asset that manifest.json lists must exist, match its size and
SHA-256, and tamil_nadu_hospitals.json must be among them.

Pipeline (any failure leaves the active database untouched):
1. Parse manifest.json and validate it against domain.schema.json (datasetManifest).
2. Verify every listed asset: presence, size_bytes, sha256.
3. Validate the release JSON against dataset.schema.json (format checking on).
4. Check consistency with the manifest, referential integrity, uniqueness and semantic rules.
5. Idempotency: if the active database already holds this dataset_version with the same content hash,
   return status "unchanged". The same version with different content is rejected.
6. Write a new database to a temporary file in the same directory, in ONE transaction. Run
   PRAGMA foreign_key_check and PRAGMA integrity_check, fsync, then os.replace onto the active path.

Labelled prototype. Importing a release does not approve its clinical content.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import jsonschema

from api.v2.database import REPO_ROOT, SCHEMA_PATH, connection

DATASET_SCHEMA_PATH = REPO_ROOT / "contracts" / "v2" / "dataset.schema.json"
DOMAIN_SCHEMA_PATH = REPO_ROOT / "contracts" / "v2" / "domain.schema.json"
MANIFEST_NAME = "manifest.json"
RELEASE_JSON_NAME = "tamil_nadu_hospitals.json"
INDIA_LAT_RANGE = (6.0, 38.0)  # plausibility box beyond JSON Schema range checks (contract section 2)
INDIA_LON_RANGE = (68.0, 98.0)
STABLE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
EVIDENCE_REQUIRED_STATUSES = ("documented", "absent", "conflicting")
MAX_REPORTED_ERRORS = 50

Record = dict[str, Any]

RELEASE_MANIFEST_SCHEMA: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "required": ["dataset_version", "schema_version", "generated_at", "source_cutoff", "demo", "synthetic",
                 "counts", "assets"],
    "properties": {
        "dataset_version": {"type": "string", "pattern": r"^[a-z0-9][a-z0-9._-]{0,63}$"},
        "schema_version": {"const": "2.0.0"},
        "generated_at": {"type": "string", "format": "date-time"},
        "source_cutoff": {"type": ["string", "null"]},
        "demo": {"type": "boolean"},
        "synthetic": {"type": "boolean"},
        "counts": {
            "type": "object",
            "required": ["hospitals"],
            "properties": {"hospitals": {"type": "integer", "minimum": 0}},
        },
        "assets": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name", "bytes", "sha256"],
                "properties": {
                    "name": {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,127}$"},
                    "bytes": {"type": "integer", "minimum": 0},
                    "sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
                    "role": {"type": "string"},
                },
            },
        },
    },
}


class ReleaseRejected(Exception):
    """The release failed verification or validation. Nothing was changed."""

    def __init__(self, errors: Sequence[str]) -> None:
        self.errors = list(errors)
        detail = "; ".join(self.errors[:3])
        super().__init__(f"release rejected: {len(self.errors)} error(s): {detail}")


class ImportFailed(RuntimeError):
    """The staging database could not be built or verified. The active database is untouched."""


@dataclass(frozen=True)
class ImportResult:
    status: str  # "activated" or "unchanged"
    dataset_version: str
    content_sha256: str
    db_path: Path
    db_sha256: str
    counts: dict[str, int]


def import_release(release_dir: Path | str, db_path: Path | str) -> ImportResult:
    """Verify a release directory and activate it as the database at db_path."""
    release = Path(release_dir)
    target = Path(db_path)
    manifest_bytes = _read_required(release / MANIFEST_NAME)
    manifest = _load_json(manifest_bytes, MANIFEST_NAME)
    _raise_if(_manifest_validator().iter_errors(manifest), "manifest.json")

    release_bytes, asset_errors = _verify_assets(release, manifest)
    if asset_errors or release_bytes is None:
        raise ReleaseRejected(asset_errors)
    doc = _load_json(release_bytes, RELEASE_JSON_NAME)
    _raise_if(_dataset_validator().iter_errors(doc), RELEASE_JSON_NAME)

    errors = _integrity_errors(doc, manifest)
    if errors:
        raise ReleaseRejected(errors)

    content_sha = _sha256(release_bytes)
    existing = _existing_release(target)
    if existing is not None and existing[0] == doc["dataset_version"]:
        if existing[1] == content_sha:
            return ImportResult("unchanged", doc["dataset_version"], content_sha, target,
                                _sha256_file(target), _counts(doc))
        message = (
            f"dataset_version {doc['dataset_version']} is already active with different content; "
            "publish a new dataset_version instead"
        )
        raise ReleaseRejected([message])

    manifest_text = manifest_bytes.decode("utf-8")
    counts, db_sha = _activate(doc, manifest_text, content_sha, target)
    return ImportResult("activated", doc["dataset_version"], content_sha, target, db_sha, counts)


# ---------------------------------------------------------------- verification and validation


def _read_required(path: Path) -> bytes:
    if not path.is_file():
        raise ReleaseRejected([f"{path.name} is missing from the release directory"])
    return path.read_bytes()


def _load_json(data: bytes, name: str) -> Record:
    def _reject_constant(token: str) -> None:
        raise ValueError(f"non-standard JSON constant {token}")

    try:
        value = json.loads(data.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError) as exc:
        raise ReleaseRejected([f"{name} is not valid JSON: {exc}"]) from exc
    if not isinstance(value, dict):
        raise ReleaseRejected([f"{name} must be a JSON object"])
    return value


def _verify_assets(release: Path, manifest: Record) -> tuple[bytes | None, list[str]]:
    errors: list[str] = []
    release_bytes: bytes | None = None
    seen: set[str] = set()
    for asset in manifest["assets"]:
        name = asset["name"]
        if name in seen:
            errors.append(f"duplicate asset listed in manifest: {name}")
            continue
        seen.add(name)
        path = release / name
        if not path.is_file():
            errors.append(f"asset missing: {name}")
            continue
        data = path.read_bytes()
        if len(data) != asset["bytes"]:
            errors.append(f"asset size mismatch: {name} (manifest {asset['bytes']}, actual {len(data)})")
        if _sha256(data) != asset["sha256"]:
            errors.append(f"asset sha256 mismatch: {name}")
        if name == RELEASE_JSON_NAME:
            release_bytes = data
    if RELEASE_JSON_NAME not in seen:
        errors.append(f"manifest does not list {RELEASE_JSON_NAME}")
    return release_bytes, errors


def _format_checker() -> jsonschema.FormatChecker:
    checker = jsonschema.FormatChecker()
    if "date-time" not in checker.checkers:  # rfc3339-validator not installed: fall back to fromisoformat
        @checker.checks("date-time")
        def _date_time(value: object) -> bool:
            if not isinstance(value, str):
                return True
            datetime.fromisoformat(value)
            return True
    return checker


def _dataset_validator() -> jsonschema.Draft202012Validator:
    schema = json.loads(DATASET_SCHEMA_PATH.read_text(encoding="utf-8"))
    return jsonschema.Draft202012Validator(schema, format_checker=_format_checker())


def _manifest_validator() -> jsonschema.Draft202012Validator:
    """Release manifest as written by the statewide build (data contract section 7)."""
    return jsonschema.Draft202012Validator(RELEASE_MANIFEST_SCHEMA, format_checker=_format_checker())


def _raise_if(errors: Iterable[jsonschema.ValidationError], name: str) -> None:
    messages = []
    for err in sorted(errors, key=lambda e: [str(p) for p in e.absolute_path]):
        where = "/".join(str(p) for p in err.absolute_path) or "<root>"
        messages.append(f"{name} schema {where}: {err.message}")
    if messages:
        raise ReleaseRejected(messages)


def _integrity_errors(doc: Record, manifest: Record) -> list[str]:
    errors: list[str] = []
    add = errors.append
    _check_manifest_consistency(doc, manifest, add)

    hospitals: list[Record] = doc["hospitals"]
    blood_centres: list[Record] = doc["blood_centres"]
    sources = _index(doc["sources"], "source_id", "source", add)
    evidence = _index(doc["evidence"], "evidence_id", "evidence", add)
    catalog = _index(doc["capability_catalog"], "capability_code", "capability catalog", add)
    hospital_by_id = _index(hospitals, "hospital_id", "hospital", add)
    bc_by_id = _index(blood_centres, "blood_centre_id", "blood centre", add)
    _index(doc["identity_review"], "review_id", "identity review", add)
    for hid in hospital_by_id:
        if hid in bc_by_id:
            add(f"id {hid} is used by both a hospital and a blood centre")
    for hid in [*hospital_by_id, *bc_by_id]:
        if not STABLE_ID.match(hid):
            add(f"id {hid!r} does not match the stable id pattern")
    for record in doc["evidence"]:
        if record["source_id"] not in sources:
            add(f"evidence {record['evidence_id']}: unknown source {record['source_id']}")
        if not STABLE_ID.match(record["evidence_id"]):
            add(f"evidence id {record['evidence_id']!r} does not match the stable id pattern")

    contact_ids: set[str] = set()
    candidates: set[str] = set()
    for review in doc["identity_review"]:
        where = f"identity review {review['review_id']}"
        if review["source_id"] not in sources:
            add(f"{where}: unknown source {review['source_id']}")
        for candidate in review["candidate_hospital_ids"]:
            candidates.add(candidate)
            if candidate not in hospital_by_id:
                add(f"{where}: candidate {candidate} is not a hospital")

    ctx = _Ctx(evidence=evidence, sources=sources, catalog=catalog, contact_ids=contact_ids, add=add)
    for h in hospitals:
        _check_hospital(h, doc, ctx, bc_by_id, candidates)
    for bc in blood_centres:
        _check_blood_centre(bc, doc, ctx, hospital_by_id)
    return errors


@dataclass
class _Ctx:
    evidence: dict[str, Record]
    sources: dict[str, Record]
    catalog: dict[str, Record]
    contact_ids: set[str]
    add: Callable[[str], object]


def _check_manifest_consistency(doc: Record, manifest: Record, add: Callable[[str], object]) -> None:
    if doc["dataset_version"] != manifest["dataset_version"]:
        add(f"dataset_version {doc['dataset_version']} does not match manifest {manifest['dataset_version']}")
    if doc["generated_at"] != manifest["generated_at"]:
        add("generated_at differs between release and manifest")
    if doc["demo"] != manifest["demo"]:
        add(f"demo flag mismatch: release {doc['demo']}, manifest {manifest['demo']}")
    if doc["synthetic"] != manifest["synthetic"]:
        add(f"synthetic flag mismatch: release {doc['synthetic']}, manifest {manifest['synthetic']}")
    if doc["synthetic"] and not doc["demo"]:
        add("synthetic data must be labelled demo")
    if manifest["counts"]["hospitals"] != len(doc["hospitals"]):
        add(f"hospital count mismatch: manifest {manifest['counts']['hospitals']}, release {len(doc['hospitals'])}")
    cutoff, manifest_cutoff = doc["source_cutoff"], manifest["source_cutoff"]
    if (cutoff is None) != (manifest_cutoff is None) or (cutoff and not manifest_cutoff.startswith(cutoff)):
        add("source_cutoff differs between release and manifest")


def _index(items: Iterable[Record], key: str, label: str, add: Callable[[str], object]) -> dict[str, Record]:
    index: dict[str, Record] = {}
    for item in items:
        value = item[key]
        if value in index:
            add(f"duplicate {label} id {value}")
        else:
            index[value] = item
    return index


def _check_coordinates(coords: Mapping[str, float] | None, where: str, add: Callable[[str], object]) -> None:
    if coords is None:
        return
    lat_ok = INDIA_LAT_RANGE[0] <= coords["lat"] <= INDIA_LAT_RANGE[1]
    lon_ok = INDIA_LON_RANGE[0] <= coords["lon"] <= INDIA_LON_RANGE[1]
    if not (lat_ok and lon_ok):
        add(f"{where}: coordinates outside the India plausibility box")


def _check_evidence_ids(ids: Iterable[str], where: str, ctx: _Ctx) -> None:
    for evidence_id in ids:
        if evidence_id not in ctx.evidence:
            ctx.add(f"{where}: unknown evidence id {evidence_id}")


def _check_schedule(schedule: Record | None, where: str, ctx: _Ctx) -> None:
    if schedule is None:
        return
    if not schedule["evidence_ids"]:
        ctx.add(f"{where}: schedule requires field-level evidence")
    _check_evidence_ids(schedule["evidence_ids"], where, ctx)
    intervals = schedule["weekly_hours"]
    if schedule["always_open"] and intervals:
        ctx.add(f"{where}: always_open conflicts with weekly_hours")
    seen: set[tuple[Any, ...]] = set()
    for interval in intervals:
        key = (interval["weekday"], interval["opens_at"], interval["closes_at"], interval["end_day_offset"])
        if key in seen:
            ctx.add(f"{where}: duplicate interval {key}")
        seen.add(key)
        opens, closes, offset = interval["opens_at"], interval["closes_at"], interval["end_day_offset"]
        if opens == closes:
            ctx.add(f"{where}: interval opens and closes at {opens}")
        # Zero-padded HH:MM strings compare in time order.
        if (closes < opens) != (offset == 1):
            ctx.add(f"{where}: end_day_offset {offset} is inconsistent with {opens}-{closes}")


def _check_capabilities(caps: Sequence[Record], where: str, ctx: _Ctx) -> None:
    seen: set[str] = set()
    for cap in caps:
        code = cap["capability_code"]
        label = f"{where} capability {code}"
        if code in seen:
            ctx.add(f"{label}: duplicate capability")
        seen.add(code)
        if code not in ctx.catalog:
            ctx.add(f"{label}: code is not in the capability catalog")
        if cap["status"] in EVIDENCE_REQUIRED_STATUSES and not cap["evidence_ids"]:
            ctx.add(f"{label}: status {cap['status']} requires evidence")
        if cap["quantity"] is not None and not cap["evidence_ids"]:
            ctx.add(f"{label}: quantity requires evidence")
        _check_evidence_ids(cap["evidence_ids"], label, ctx)
        _check_schedule(cap["schedule"], f"{label} schedule", ctx)


def _check_contacts(contacts: Sequence[Record], where: str, ctx: _Ctx) -> None:
    for contact in contacts:
        cid = contact["contact_id"]
        label = f"{where} contact {cid}"
        if cid in ctx.contact_ids:
            ctx.add(f"duplicate contact id {cid}")
        ctx.contact_ids.add(cid)
        if not contact["evidence_ids"]:
            ctx.add(f"{label}: contact requires evidence")
        _check_evidence_ids(contact["evidence_ids"], label, ctx)
        if contact["verification"] == "human_verified" and contact["verified_at"] is None:
            ctx.add(f"{label}: human_verified requires verified_at")


def _check_hospital(h: Record, doc: Record, ctx: _Ctx, bc_by_id: dict[str, Record],
                    candidates: set[str]) -> None:
    hid = h["hospital_id"]
    where = f"hospital {hid}"
    add = ctx.add
    if not h["name"]["en"].strip():
        add(f"{where}: name.en is empty")
    if h["synthetic"] != doc["synthetic"]:
        add(f"{where}: synthetic flag differs from release")
    _check_evidence_ids(h["evidence_ids"], where, ctx)
    _check_coordinates(h["coordinates"], f"{where} coordinates", add)
    _check_coordinates(h["entrance_coordinates"], f"{where} entrance coordinates", add)
    if h["coordinates"] is None and h["coordinates_verified"]:
        add(f"{where}: coordinates_verified without coordinates")
    if h["entrance_coordinates"] is None and h["entrance_coordinates_verified"]:
        add(f"{where}: entrance_coordinates_verified without entrance coordinates")

    seen_ext: set[tuple[str, str]] = set()
    for ext in h["external_ids"]:
        key = (ext["namespace"], ext["value"])
        if key in seen_ext:
            add(f"{where}: duplicate external id {key}")
        seen_ext.add(key)
        if not ext["evidence_ids"]:
            add(f"{where}: external id {key} requires evidence")
        _check_evidence_ids(ext["evidence_ids"], f"{where} external id {key}", ctx)

    # Several field_evidence entries may name one field (conflicting or differently sourced claims are kept).
    # The same evidence id may not appear twice for one field: that would be an ambiguous link.
    seen_field_evidence: set[tuple[str, str]] = set()
    for fe in h["field_evidence"]:
        path = fe["field_path"]
        if not path.startswith("/"):
            add(f"{where}: field_path {path!r} is not a JSON pointer")
        for evidence_id in fe["evidence_ids"]:
            if (path, evidence_id) in seen_field_evidence:
                add(f"{where}: evidence {evidence_id} listed twice for field {path}")
            seen_field_evidence.add((path, evidence_id))
        _check_evidence_ids(fe["evidence_ids"], f"{where} field {path}", ctx)

    _check_capabilities(h["capabilities"], where, ctx)
    _check_schedule(h["hospital_schedule"], f"{where} hospital_schedule", ctx)

    seen_specs: set[tuple[str, str]] = set()
    for spec in h["scheme_specialties"]:
        key = (spec["source_id"], spec["source_flag"])
        if key in seen_specs:
            add(f"{where}: duplicate scheme specialty {key}")
        seen_specs.add(key)
        if spec["source_id"] not in ctx.sources:
            add(f"{where}: scheme specialty unknown source {spec['source_id']}")
        if spec["listed"] is not None and not spec["evidence_ids"]:
            add(f"{where}: scheme specialty {spec['source_flag']} requires evidence")
        _check_evidence_ids(spec["evidence_ids"], f"{where} scheme specialty {spec['source_flag']}", ctx)

    for designation in h["designations"]:
        if designation["status"] != "unknown" and not designation["evidence_ids"]:
            add(f"{where}: designation {designation['scheme']} requires evidence")
        _check_evidence_ids(designation["evidence_ids"], f"{where} designation {designation['scheme']}", ctx)

    _check_contacts(h["contacts"], where, ctx)
    phone_contacts = [c for c in h["contacts"] if c["channel"] == "phone"]
    emergency = h["emergency_phone"]
    if emergency is not None and not any(c["value"] == emergency for c in phone_contacts):
        add(f"{where}: emergency_phone has no matching phone contact")
    if h["phone_verified"]:
        if emergency is None:
            add(f"{where}: phone_verified without emergency_phone")
        elif not any(c["value"] == emergency and c["verification"] == "human_verified" for c in phone_contacts):
            add(f"{where}: phone_verified requires a human_verified phone contact with the same number")

    for bc_id in h["associated_blood_centre_ids"]:
        bc = bc_by_id.get(bc_id)
        if bc is None:
            add(f"{where}: unknown associated blood centre {bc_id}")
        elif bc["associated_hospital_id"] != hid:
            add(f"{where}: blood centre {bc_id} does not point back to this hospital")

    if h["identity_match_status"] == "review_required" and hid not in candidates:
        add(f"{where}: review_required but no identity review lists it as a candidate")


def _check_blood_centre(bc: Record, doc: Record, ctx: _Ctx, hospital_by_id: dict[str, Record]) -> None:
    bid = bc["blood_centre_id"]
    where = f"blood centre {bid}"
    add = ctx.add
    if not bc["name"]["en"].strip():
        add(f"{where}: name.en is empty")
    if bc["synthetic"] != doc["synthetic"]:
        add(f"{where}: synthetic flag differs from release")
    associated = bc["associated_hospital_id"]
    if associated is not None:
        hospital = hospital_by_id.get(associated)
        if hospital is None:
            add(f"{where}: unknown associated hospital {associated}")
        elif bid not in hospital["associated_blood_centre_ids"]:
            add(f"{where}: hospital {associated} does not list this blood centre")
    _check_coordinates(bc["coordinates"], f"{where} coordinates", add)
    if bc["coordinates"] is None and bc["coordinates_verified"]:
        add(f"{where}: coordinates_verified without coordinates")
    _check_evidence_ids(bc["evidence_ids"], where, ctx)
    _check_contacts(bc["contacts"], where, ctx)
    _check_schedule(bc["schedule"], f"{where} schedule", ctx)
    _check_capabilities(bc["capabilities"], where, ctx)


# ---------------------------------------------------------------- database build and activation


def _existing_release(db_path: Path) -> tuple[str, str] | None:
    if not db_path.exists():
        return None
    try:
        with connection(db_path, readonly=True) as conn:
            rows = conn.execute("SELECT dataset_version, content_sha256 FROM v2_dataset_release").fetchall()
    except sqlite3.Error as exc:
        raise ReleaseRejected([f"existing database {db_path.name} is not a readable v2 release: {exc}"]) from exc
    if len(rows) != 1:
        raise ReleaseRejected([f"existing database {db_path.name} does not hold exactly one release"])
    return rows[0][0], rows[0][1]


def _activate(doc: Record, manifest_text: str, content_sha: str, db_path: Path) -> tuple[dict[str, int], str]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    staging = db_path.with_name(f".{db_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        counts = _write_staging(staging, doc, manifest_text, content_sha)
        _fsync_file(staging)
        digest = _sha256_file(staging)
        os.replace(staging, db_path)
    except BaseException:
        _remove_quietly(staging)
        raise
    _fsync_dir(db_path.parent)
    return counts, digest


def _write_staging(path: Path, doc: Record, manifest_text: str, content_sha: str) -> dict[str, int]:
    with connection(path) as conn:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.execute("BEGIN IMMEDIATE")
        try:
            counts = _Writer(conn).write(doc, manifest_text, content_sha)
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ImportFailed(f"foreign_key_check reported {len(violations)} violation(s)")
        integrity = [row[0] for row in conn.execute("PRAGMA integrity_check").fetchall()]
        if integrity != ["ok"]:
            raise ImportFailed(f"integrity_check failed: {'; '.join(integrity[:5])}")
    return counts


class _Writer:
    """Writes one validated release into an empty schema. Runs inside the caller's transaction."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.next_schedule = 1
        self.next_designation = 1
        self.counts: dict[str, int] = {}

    def _count(self, key: str, amount: int = 1) -> None:
        self.counts[key] = self.counts.get(key, 0) + amount

    def write(self, doc: Record, manifest_text: str, content_sha: str) -> dict[str, int]:
        conn = self.conn
        conn.execute(
            "INSERT INTO v2_dataset_release (dataset_version, schema_version, generated_at, source_cutoff, state, "
            "demo, synthetic, hospital_count, district_count, content_sha256, manifest_json, activated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                doc["dataset_version"], doc["schema_version"], doc["generated_at"], doc["source_cutoff"],
                doc["state"], int(doc["demo"]), int(doc["synthetic"]), len(doc["hospitals"]),
                len({h["district"] for h in doc["hospitals"] if h["district"]}), content_sha, manifest_text,
                datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            ),
        )
        for source in doc["sources"]:
            conn.execute(
                "INSERT INTO v2_source (source_id, source_name, filename, source_url, sha256, source_data_date, "
                "source_data_period, retrieved_at, access_terms, source_kind) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (source["source_id"], source["source_name"], source["filename"], source["source_url"],
                 source["sha256"], source["source_data_date"], source["source_data_period"],
                 source["retrieved_at"], source["access_terms"], source["source_kind"]),
            )
            self._count("sources")
        for ev in doc["evidence"]:
            conn.execute(
                "INSERT INTO v2_evidence (evidence_id, source_id, source_record_id, source_row_number, "
                "source_page_number, source_field, claim, source_data_date, retrieved_at, verified_at, "
                "verification, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (ev["evidence_id"], ev["source_id"], ev["source_record_id"], ev["source_row_number"],
                 ev["source_page_number"], ev["source_field"], ev["claim"], ev["source_data_date"],
                 ev["retrieved_at"], ev["verified_at"], ev["verification"], ev["notes"]),
            )
            self._count("evidence")
        for cap in doc["capability_catalog"]:
            conn.execute(
                "INSERT INTO v2_capability (capability_code, label, category, unit, description) VALUES (?, ?, ?, ?, ?)",
                (cap["capability_code"], cap["label"], cap["category"], cap["unit"], cap["description"]),
            )
            self._count("capability_catalog")

        spatial: list[tuple[str, float, float]] = []
        for h in doc["hospitals"]:
            self._hospital(h)
            if h["coordinates"] is not None:
                spatial.append((h["hospital_id"], h["coordinates"]["lat"], h["coordinates"]["lon"]))
        for bc in doc["blood_centres"]:
            self._blood_centre(bc)
        for h in doc["hospitals"]:
            self._contacts(h["contacts"], hospital_id=h["hospital_id"])
        for bc in doc["blood_centres"]:
            self._contacts(bc["contacts"], blood_centre_id=bc["blood_centre_id"])
        for review in doc["identity_review"]:
            conn.execute(
                "INSERT INTO v2_identity_review (review_id, source_id, source_record_id, candidate_hospital_ids, "
                "reason, status) VALUES (?, ?, ?, ?, ?, ?)",
                (review["review_id"], review["source_id"], review["source_record_id"],
                 json.dumps(review["candidate_hospital_ids"]), review["reason"], review["status"]),
            )
            self._count("identity_reviews")
        self._spatial(spatial)
        return self.counts

    def _links(self, evidence_ids: Iterable[str], subject_type: str, subject_id: str,
               field_path: str = "", status: str | None = None) -> None:
        rows = [(e, subject_type, subject_id, field_path, status) for e in evidence_ids]
        if rows:
            self.conn.executemany(
                "INSERT INTO v2_evidence_link (evidence_id, subject_type, subject_id, field_path, status) "
                "VALUES (?, ?, ?, ?, ?)",
                rows,
            )

    def _schedule(self, owner_kind: str, owner_key: str, schedule: Record | None) -> int | None:
        if schedule is None:
            return None
        sid = self.next_schedule
        self.next_schedule += 1
        always = None if schedule["always_open"] is None else int(schedule["always_open"])
        self.conn.execute(
            "INSERT INTO v2_schedule (schedule_id, owner_kind, owner_key, timezone, always_open, last_verified_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (sid, owner_kind, owner_key, schedule["timezone"], always, schedule["last_verified_at"]),
        )
        self.conn.executemany(
            "INSERT INTO v2_schedule_interval (schedule_id, weekday, opens_at, closes_at, end_day_offset) "
            "VALUES (?, ?, ?, ?, ?)",
            [(sid, iv["weekday"], iv["opens_at"], iv["closes_at"], iv["end_day_offset"])
             for iv in schedule["weekly_hours"]],
        )
        self._links(schedule["evidence_ids"], "schedule", owner_key)
        self._count("schedules")
        return sid

    def _capabilities(self, table: str, owner_column: str, owner_id: str, caps: Sequence[Record],
                      subject_type: str, owner_kind: str) -> None:
        for cap in caps:
            code = cap["capability_code"]
            key = f"{owner_id}|{code}"
            sid = self._schedule(owner_kind, key, cap["schedule"])
            self.conn.execute(
                f"INSERT INTO {table} ({owner_column}, capability_code, status, quantity, schedule_id, "
                "coverage_type, last_verified_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (owner_id, code, cap["status"], cap["quantity"], sid, cap["coverage_type"],
                 cap["last_verified_at"]),
            )
            self._links(cap["evidence_ids"], subject_type, key)
            self._count(table)

    def _hospital(self, h: Record) -> None:
        hid = h["hospital_id"]
        schedule_id = self._schedule("hospital", hid, h["hospital_schedule"])
        coords = h["coordinates"] or {"lat": None, "lon": None}
        entrance = h["entrance_coordinates"] or {"lat": None, "lon": None}
        self.conn.execute(
            """INSERT INTO v2_hospital (hospital_id, name_en, name_ta, state, district, district_code, taluk, city,
            locality, address, pincode, lat, lon, entrance_lat, entrance_lon, coordinate_source,
            coordinates_verified, entrance_coordinates_verified, coordinate_accuracy_m, ownership, facility_type,
            facility_type_raw, speciality_type, system_of_medicine, system_of_medicine_raw, registration_status,
            registration_applied_date, operational_status, emergency_phone, phone_verified, total_beds,
            icu_beds_total, nicu_beds_total, picu_beds_total, operation_theatre_count, schedule_id,
            identity_match_status, conflicting_fields, missing_fields, last_verified_at, synthetic)
            VALUES (:hospital_id, :name_en, :name_ta, :state, :district, :district_code, :taluk, :city,
            :locality, :address, :pincode, :lat, :lon, :entrance_lat, :entrance_lon, :coordinate_source,
            :coordinates_verified, :entrance_coordinates_verified, :coordinate_accuracy_m, :ownership,
            :facility_type, :facility_type_raw, :speciality_type, :system_of_medicine, :system_of_medicine_raw,
            :registration_status, :registration_applied_date, :operational_status, :emergency_phone,
            :phone_verified, :total_beds, :icu_beds_total, :nicu_beds_total, :picu_beds_total,
            :operation_theatre_count, :schedule_id, :identity_match_status, :conflicting_fields,
            :missing_fields, :last_verified_at, :synthetic)""",
            {
                "hospital_id": hid, "name_en": h["name"]["en"], "name_ta": h["name"]["ta"], "state": h["state"],
                "district": h["district"], "district_code": h["district_code"], "taluk": h["taluk"],
                "city": h["city"], "locality": h["locality"], "address": h["address"], "pincode": h["pincode"],
                "lat": coords["lat"], "lon": coords["lon"], "entrance_lat": entrance["lat"],
                "entrance_lon": entrance["lon"], "coordinate_source": h["coordinate_source"],
                "coordinates_verified": int(h["coordinates_verified"]),
                "entrance_coordinates_verified": int(h["entrance_coordinates_verified"]),
                "coordinate_accuracy_m": h["coordinate_accuracy_m"], "ownership": h["ownership"],
                "facility_type": h["facility_type"], "facility_type_raw": h["facility_type_raw"],
                "speciality_type": h["speciality_type"], "system_of_medicine": h["system_of_medicine"],
                "system_of_medicine_raw": h["system_of_medicine_raw"],
                "registration_status": h["registration_status"],
                "registration_applied_date": h["registration_applied_date"],
                "operational_status": h["operational_status"], "emergency_phone": h["emergency_phone"],
                "phone_verified": int(h["phone_verified"]), "total_beds": h["total_beds"],
                "icu_beds_total": h["icu_beds_total"], "nicu_beds_total": h["nicu_beds_total"],
                "picu_beds_total": h["picu_beds_total"],
                "operation_theatre_count": h["operation_theatre_count"], "schedule_id": schedule_id,
                "identity_match_status": h["identity_match_status"],
                "conflicting_fields": json.dumps(sorted(h["conflicting_fields"])),
                "missing_fields": json.dumps(sorted(h["missing_fields"])),
                "last_verified_at": h["last_verified_at"], "synthetic": int(h["synthetic"]),
            },
        )
        self._count("hospitals")
        self.conn.executemany("INSERT INTO v2_hospital_alias (hospital_id, alias) VALUES (?, ?)",
                              [(hid, alias) for alias in h["alternate_names"]])
        for ext in h["external_ids"]:
            self.conn.execute("INSERT INTO v2_external_id (hospital_id, namespace, value) VALUES (?, ?, ?)",
                              (hid, ext["namespace"], ext["value"]))
            self._links(ext["evidence_ids"], "external_id", f"{hid}|{ext['namespace']}|{ext['value']}")
        self._capabilities("v2_hospital_capability", "hospital_id", hid, h["capabilities"],
                           "hospital_capability", "hospital_capability")
        for spec in h["scheme_specialties"]:
            self.conn.execute(
                "INSERT INTO v2_scheme_specialty (hospital_id, source_id, source_flag, listed) VALUES (?, ?, ?, ?)",
                (hid, spec["source_id"], spec["source_flag"],
                 None if spec["listed"] is None else int(spec["listed"])),
            )
            self._links(spec["evidence_ids"], "scheme_specialty",
                        f"{hid}|{spec['source_id']}|{spec['source_flag']}")
            self._count("scheme_specialties")
        for d in h["designations"]:
            did = self.next_designation
            self.next_designation += 1
            self.conn.execute(
                "INSERT INTO v2_designation (designation_id, hospital_id, scheme, level, status, grade, tpa, "
                "directorate, edc_raw, edc_date_raw, source_year) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (did, hid, d["scheme"], d["level"], d["status"], d["grade"], d["tpa"], d["directorate"],
                 d["edc_raw"], d["edc_date_raw"], d["source_year"]),
            )
            self._links(d["evidence_ids"], "designation", str(did))
            self._count("designations")
        self._links(h["evidence_ids"], "hospital", hid)
        for fe in h["field_evidence"]:
            self._links(fe["evidence_ids"], "hospital", hid, fe["field_path"], fe["status"])

    def _blood_centre(self, bc: Record) -> None:
        bid = bc["blood_centre_id"]
        schedule_id = self._schedule("blood_centre", bid, bc["schedule"])
        coords = bc["coordinates"] or {"lat": None, "lon": None}
        self.conn.execute(
            "INSERT INTO v2_blood_centre (blood_centre_id, name_en, name_ta, centre_type, associated_hospital_id, "
            "district, address, lat, lon, coordinates_verified, schedule_id, license_status, license_number, "
            "license_expiry, last_verified_at, synthetic) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (bid, bc["name"]["en"], bc["name"]["ta"], bc["centre_type"], bc["associated_hospital_id"],
             bc["district"], bc["address"], coords["lat"], coords["lon"], int(bc["coordinates_verified"]),
             schedule_id, bc["license_status"], bc["license_number"], bc["license_expiry"],
             bc["last_verified_at"], int(bc["synthetic"])),
        )
        self._count("blood_centres")
        self._capabilities("v2_blood_centre_capability", "blood_centre_id", bid, bc["capabilities"],
                           "blood_centre_capability", "blood_centre_capability")
        self._links(bc["evidence_ids"], "blood_centre", bid)
        for fe in bc["field_evidence"]:
            self._links(fe["evidence_ids"], "blood_centre", bid, fe["field_path"], fe["status"])

    def _contacts(self, contacts: Sequence[Record], hospital_id: str | None = None,
                  blood_centre_id: str | None = None) -> None:
        for c in contacts:
            self.conn.execute(
                "INSERT INTO v2_contact (contact_id, hospital_id, blood_centre_id, kind, channel, value, "
                "verification, verified_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (c["contact_id"], hospital_id, blood_centre_id, c["kind"], c["channel"], c["value"],
                 c["verification"], c["verified_at"]),
            )
            self._links(c["evidence_ids"], "contact", c["contact_id"])
            self._count("contacts")

    def _spatial(self, points: list[tuple[str, float, float]]) -> None:
        for spatial_id, (hospital_id, lat, lon) in enumerate(sorted(points), start=1):
            self.conn.execute("INSERT INTO v2_hospital_spatial_key (spatial_id, hospital_id) VALUES (?, ?)",
                              (spatial_id, hospital_id))
            self.conn.execute(
                "INSERT INTO v2_hospital_spatial (spatial_id, min_lat, max_lat, min_lon, max_lon) "
                "VALUES (?, ?, ?, ?, ?)",
                (spatial_id, lat, lat, lon, lon),
            )
        self._count("spatial_points", len(points))


# ---------------------------------------------------------------- file helpers


def _counts(doc: Record) -> dict[str, int]:
    return {
        "hospitals": len(doc["hospitals"]),
        "blood_centres": len(doc["blood_centres"]),
        "sources": len(doc["sources"]),
        "evidence": len(doc["evidence"]),
        "capability_catalog": len(doc["capability_catalog"]),
        "identity_reviews": len(doc["identity_review"]),
    }


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256(path.read_bytes())


def _fsync_file(path: Path) -> None:
    with open(path, "r+b") as handle:
        os.fsync(handle.fileno())


def _fsync_dir(path: Path) -> None:
    try:  # directory fsync is not available on Windows; best effort
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _remove_quietly(path: Path) -> None:
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass
