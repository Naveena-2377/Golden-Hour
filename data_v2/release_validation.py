"""Validation for the statewide-001 release: JSON Schema, references, SQLite integrity, leakage scan."""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from data_v2.districts import OFFICIAL_DISTRICTS

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = REPO_ROOT / "contracts" / "v2" / "dataset.schema.json"

# A bare 10-digit run. Letters or digits on either side mean it is part of a hash or an id
# (for example inside a sha256 hex string), not a phone number.
TEN_DIGITS = re.compile(r"(?<![A-Za-z0-9])\d{10}(?![A-Za-z0-9])")
# Phone-like groups with a separator, such as an STD code with a line number.
PHONE_LIKE = re.compile(r"(?<![\w.+-])(?:\+?\d{1,3}[- ])?0?\d{2,5}[- ]\d{6,8}(?![\w-])")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def load_schema() -> dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def validate_document(document: dict[str, Any]) -> None:
    """Raise ``ValueError`` listing the first schema violations (format checking enabled)."""
    validator = Draft202012Validator(load_schema(), format_checker=FormatChecker())
    errors = sorted(validator.iter_errors(document), key=lambda e: list(e.absolute_path))
    if errors:
        lines = [
            f"{'/'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message[:200]}"
            for e in errors[:10]
        ]
        raise ValueError(f"{len(errors)} schema violation(s): " + " | ".join(lines))


def reference_problems(document: dict[str, Any]) -> list[str]:
    """Referential and uniqueness checks the JSON Schema cannot express."""
    problems: list[str] = []
    sources = {s["source_id"] for s in document["sources"]}
    evidence_ids = [e["evidence_id"] for e in document["evidence"]]
    evidence = set(evidence_ids)
    hospital_ids = [h["hospital_id"] for h in document["hospitals"]]
    hospitals = set(hospital_ids)
    catalog = {c["capability_code"] for c in document["capability_catalog"]}
    districts = set(OFFICIAL_DISTRICTS)
    for name, values in (("source_id", [s["source_id"] for s in document["sources"]]),
                         ("evidence_id", evidence_ids), ("hospital_id", hospital_ids),
                         ("review_id", [r["review_id"] for r in document["identity_review"]])):
        if len(values) != len(set(values)):
            problems.append(f"duplicate {name} values")
    for e in document["evidence"]:
        if e["source_id"] not in sources:
            problems.append(f"evidence {e['evidence_id']} unknown source {e['source_id']}")
    for h in document["hospitals"]:
        hid = h["hospital_id"]
        if h["district"] is not None and h["district"] not in districts:
            problems.append(f"{hid} district not in 38-district list")
        for ref in h["evidence_ids"]:
            if ref not in evidence:
                problems.append(f"{hid} evidence_ids -> missing {ref}")
        for fe in h["field_evidence"]:
            for ref in fe["evidence_ids"]:
                if ref not in evidence:
                    problems.append(f"{hid} field_evidence {fe['field_path']} -> missing {ref}")
        for ext in h["external_ids"]:
            for ref in ext["evidence_ids"]:
                if ref not in evidence:
                    problems.append(f"{hid} external_id -> missing {ref}")
        for des in h["designations"]:
            if des["scheme"] not in ("NK-48", "CMCHIS"):
                problems.append(f"{hid} designation scheme {des['scheme']} not in allowed set")
            for ref in des["evidence_ids"]:
                if ref not in evidence:
                    problems.append(f"{hid} designation -> missing {ref}")
        for spec in h["scheme_specialties"]:
            if spec["source_id"] not in sources:
                problems.append(f"{hid} scheme_specialty unknown source {spec['source_id']}")
            for ref in spec["evidence_ids"]:
                if ref not in evidence:
                    problems.append(f"{hid} scheme_specialty -> missing {ref}")
        for cap in h["capabilities"]:
            if cap["capability_code"] not in catalog:
                problems.append(f"{hid} capability {cap['capability_code']} not in catalog")
        if h["availability"]:
            problems.append(f"{hid} availability must be empty")
        if h["operational_status"] != "unknown":
            problems.append(f"{hid} operational_status asserted without evidence")
    for review in document["identity_review"]:
        if review["source_id"] not in sources:
            problems.append(f"review {review['review_id']} unknown source")
        for hid in review["candidate_hospital_ids"]:
            if hid not in hospitals:
                problems.append(f"review {review['review_id']} candidate {hid} missing")
    for e in document["evidence"]:
        if e["source_page_number"] is None and e["source_row_number"] is None:
            problems.append(f"evidence {e['evidence_id']} has no row or page")
    if not isinstance(document["demo"], bool) or document["synthetic"] is not False:
        problems.append("demo must be a boolean and synthetic must be false")
    return problems


def check_database(path: Path) -> dict[str, Any]:
    connection = sqlite3.connect(str(path))
    try:
        connection.execute("PRAGMA foreign_keys = ON")
        fk_rows = connection.execute("PRAGMA foreign_key_check").fetchall()
        integrity = connection.execute("PRAGMA integrity_check").fetchall()
        indexes = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
        hospital_count = connection.execute("SELECT COUNT(*) FROM v2_hospital").fetchone()[0]
        district_count = connection.execute("SELECT COUNT(*) FROM v2_district").fetchone()[0]
    finally:
        connection.close()
    return {
        "foreign_key_violations": len(fk_rows),
        "foreign_key_first": [list(r) for r in fk_rows[:5]],
        "integrity_check": [r[0] for r in integrity],
        "indexes": sorted(indexes),
        "hospitals": hospital_count,
        "districts": district_count,
    }


def scrub_contact_numbers(text: str) -> tuple[str, int]:
    """Replace phone-like numbers in free text with a marker. Returns (text, count).

    Used on address text only: a number printed inside a source address is not confirmed as an
    institutional public contact, so it is not published. The raw source file keeps it.
    """
    removed = 0

    def mark(_match: re.Match[str]) -> str:
        nonlocal removed
        removed += 1
        return "[number removed]"

    text = PHONE_LIKE.sub(mark, text)
    text = TEN_DIGITS.sub(mark, text)
    return text, removed


def db_contact_hits(path: Path) -> list[str]:
    """Scan every text cell of the SQLite release one value at a time (no cell adjacency)."""
    hits: list[str] = []
    connection = sqlite3.connect(str(path))
    try:
        tables = [row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND sql NOT LIKE 'CREATE VIRTUAL%'"
        )]
        for table in tables:
            cursor = connection.execute(f'SELECT * FROM "{table}"')
            columns = [c[0] for c in cursor.description]
            for row in cursor:
                for column, value in zip(columns, row, strict=True):
                    if isinstance(value, str):
                        hits += [f"{table}.{column}: {hit}" for hit in contact_hits(value)]
    finally:
        connection.close()
    return hits


def contact_hits(text: str) -> list[str]:
    """Return context snippets for 10-digit runs (also spaced/dashed) and e-mail patterns."""
    hits: list[str] = []
    for pattern, label in ((TEN_DIGITS, "10-digit"), (PHONE_LIKE, "phone-like"),
                           (EMAIL, "email")):
        for match in pattern.finditer(text):
            start = max(0, match.start() - 40)
            hits.append(f"{label}: ...{text[start:match.end() + 20]!r}")
    return hits
