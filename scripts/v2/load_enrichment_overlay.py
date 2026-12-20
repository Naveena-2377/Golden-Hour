"""Load the local hospital enrichment outputs into a git-ignored SQLite overlay.

Prototype / demo. The overlay keeps source evidence separate from the released hospital table.
Unknown values stay unknown. Nothing is inferred from a missing source row.

Usage (from the repository root):

    .venv/Scripts/python.exe -I scripts/v2/load_enrichment_overlay.py

Inputs:  data/statewide/enriched/ (written by scripts/v2/enrich_hospitals.py)
Output:  data/statewide/enriched/overlay.sqlite (git-ignored, redistribution unresolved)
"""

from __future__ import annotations

import argparse
import csv
import sqlite3
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
ENRICHED_DIR = REPO_ROOT / "data" / "statewide" / "enriched"
OVERLAY_DB = ENRICHED_DIR / "overlay.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS hospital_enrichment (
    hospital_id TEXT PRIMARY KEY,
    ct_centre_2021_22 TEXT NOT NULL,
    mri_centre_2021_22 TEXT NOT NULL,
    ct_128_slice_2021_22 TEXT NOT NULL,
    directory_phone_2021_22 TEXT NOT NULL,
    operational_status TEXT NOT NULL,
    emergency_phone TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS capability_evidence (
    evidence_seq INTEGER PRIMARY KEY,
    hospital_id TEXT NOT NULL,
    field TEXT NOT NULL,
    value TEXT NOT NULL,
    status TEXT NOT NULL,
    source_id TEXT NOT NULL,
    source_period TEXT NOT NULL,
    page TEXT NOT NULL,
    note TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_capability_evidence_hospital ON capability_evidence (hospital_id);
CREATE TABLE IF NOT EXISTS identity_review (
    review_seq INTEGER PRIMARY KEY,
    source_id TEXT NOT NULL,
    source_row TEXT NOT NULL,
    source_name TEXT NOT NULL,
    decision TEXT NOT NULL,
    candidate_hospital_id TEXT NOT NULL,
    candidate_ids_considered TEXT NOT NULL,
    top_score TEXT NOT NULL,
    merge_performed TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS release_link (
    hospital_id TEXT PRIMARY KEY,
    release_hospital_id TEXT NOT NULL,
    release_dataset_version TEXT NOT NULL,
    method TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS source_registry (
    source_id TEXT PRIMARY KEY,
    file TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    bytes INTEGER NOT NULL,
    licence_status TEXT NOT NULL,
    use_in_this_run TEXT NOT NULL
);
"""

ENRICHMENT_COLUMNS = (
    "hospital_id",
    "ct_centre_2021_22",
    "mri_centre_2021_22",
    "ct_128_slice_2021_22",
    "directory_phone_2021_22",
    "operational_status",
    "emergency_phone",
)


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def release_links(hospitals: list[dict[str, str]], release_db: Path) -> tuple[str, list[tuple[str, str, str, str]]]:
    """Map overlay hospital ids to release hospital ids (read-only).

    Only one join is used: the NK48 source row (nk48_source_row) against the release external id namespace
    nk48_row_id. A row links only when that source row maps to exactly one release hospital. The CMCHIS entity
    code is not used here because 37 of its codes map to more than one release hospital.
    Returns (release dataset version, [(overlay id, release id, dataset version, method)]).
    """
    uri = release_db.resolve().as_uri() + "?mode=ro"
    rel = sqlite3.connect(uri, uri=True)
    try:
        version = rel.execute("SELECT dataset_version FROM v2_dataset_release").fetchone()[0]
        by_source: dict[str, set[str]] = {}
        for value, hospital_id in rel.execute(
            "SELECT value, hospital_id FROM v2_external_id WHERE namespace = 'nk48_row_id'"
        ):
            by_source.setdefault(value, set()).add(hospital_id)
    finally:
        rel.close()
    links = []
    for h in hospitals:
        source_row = (h.get("nk48_source_row") or "").strip()
        targets = by_source.get(source_row, set())
        if source_row and len(targets) == 1:
            links.append((h["hospital_id"], next(iter(targets)), version, "nk48_source_row=nk48_row_id"))
    return version, links


def build_overlay(enriched_dir: Path, db_path: Path, release_db: Path | None = None) -> dict[str, int]:
    """Rebuild the overlay from scratch. Returns row counts per table.

    With release_db, release_link is filled so the loader can attach facts to release hospital ids. Without it,
    release_link is empty and the loader reports the overlay as unavailable until it is rebuilt with release_db.
    """
    hospitals = _read(enriched_dir / "Tamil_Nadu_Trauma_Care_Hospitals_Enriched.csv")
    evidence = _read(enriched_dir / "Capability_Evidence.csv")
    review = _read(enriched_dir / "Hospital_Identity_Review.csv")
    sources = _read(enriched_dir / "Source_Registry.csv")

    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".sqlite.tmp")
    if tmp.exists():
        tmp.unlink()
    con = sqlite3.connect(tmp)
    try:
        con.executescript(SCHEMA)
        if release_db is not None:
            _, links = release_links(hospitals, release_db)
            con.executemany("INSERT INTO release_link VALUES (?, ?, ?, ?)", links)
        con.executemany(
            "INSERT INTO hospital_enrichment VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    h["hospital_id"],
                    h.get("ct_centre_2021_22") or "not_listed_in_source",
                    h.get("mri_centre_2021_22") or "not_listed_in_source",
                    h.get("ct_128_slice_2021_22") or "not_listed_in_source",
                    h.get("directory_phone_2021_22") or "",
                    h.get("operational_status") or "unknown",
                    h.get("emergency_phone") or "",
                )
                for h in hospitals
            ],
        )
        con.executemany(
            "INSERT INTO capability_evidence (hospital_id, field, value, status, source_id, source_period, page, note)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    e["hospital_id"],
                    e["field"],
                    e["value"],
                    e["status"],
                    e["source_id"],
                    e["source_period"],
                    e["page"],
                    e["note"],
                )
                for e in evidence
            ],
        )
        con.executemany(
            "INSERT INTO identity_review (source_id, source_row, source_name, decision, candidate_hospital_id,"
            " candidate_ids_considered, top_score, merge_performed) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    r["source_id"],
                    r["source_row"],
                    r["source_name"],
                    r["decision"],
                    r["candidate_hospital_id"],
                    r["candidate_ids_considered"],
                    r["top_score"],
                    r["merge_performed"],
                )
                for r in review
            ],
        )
        con.executemany(
            "INSERT INTO source_registry VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    s["source_id"],
                    s["file"],
                    s["sha256"],
                    int(s["bytes"]),
                    s["licence_status"],
                    s["use_in_this_run"],
                )
                for s in sources
            ],
        )
        con.commit()
        counts = {
            table: con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in (
                "hospital_enrichment",
                "capability_evidence",
                "identity_review",
                "source_registry",
            )
        }
    finally:
        con.close()
    tmp.replace(db_path)
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--enriched-dir", type=Path, default=ENRICHED_DIR)
    parser.add_argument("--db", type=Path, default=OVERLAY_DB)
    parser.add_argument(
        "--release-db",
        type=Path,
        default=None,
        help="release database (read-only) used to link overlay ids to release hospital ids",
    )
    args = parser.parse_args(argv)
    counts = build_overlay(args.enriched_dir, args.db, args.release_db)
    print(f"overlay written to {args.db}")
    for table, n in counts.items():
        print(f"  {table}: {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
