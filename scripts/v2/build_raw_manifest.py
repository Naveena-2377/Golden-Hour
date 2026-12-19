"""Build data/statewide/raw/manifest.json for the v2 statewide source snapshot.

Read-only with respect to the raw files: it hashes and counts them, never edits them.
Run from anywhere:  python scripts/v2/build_raw_manifest.py
Exit code 1 if any file is missing or any count differs from the expected value.

Owner: M1 (dataset). Contract: docs/v2/04_DATA_CONTRACT.md section 1.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import sys
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "statewide" / "raw"
OUT = RAW / "manifest.json"
RETRIEVED_ON = "2026-12-19"  # owner download date (file timestamps on the download machine)
PDF_BASE = "https://clinicalestablishments.mohfw.gov.in/sites/default/files/2026-10/"

# filename -> expected counts and provenance. Counts were verified by hand on 2026-12-19.
SOURCES = {
    "nk48-hospitals-2026-12-19.csv": {
        "source_id": "cmchis_nk48_csv", "kind": "scheme_directory", "records": 773,
        "url": "https://www.cmchistn.com/nk-48/hospitals", "data_period": None,
        "note": "NK-48 directory export. Source update timestamp per research handoff: 2026-06-25."},
    "speciality-wise-hospitals-2026-12-19.csv": {
        "source_id": "cmchis_speciality_csv", "kind": "scheme_directory", "records": 1835,
        "url": "https://www.cmchistn.com/empanelment/speciality-wise-hospital-list", "data_period": None,
        "note": "Speciality-wise listing. Not evidence of equipment, on-duty staff or readiness."},
    "tpa-hospitals-2026-12-19.csv": {
        "source_id": "cmchis_empanelment_csv", "kind": "scheme_directory", "records": 2168,
        "url": "https://cmchistn.com/empanelment", "data_period": None,
        "note": "Empanelment master with 40 specialty/procedure flags. 14 base columns plus 40 flags."},
    "tamil page1 data_with date.pdf": {
        "source_id": "mohfw_ce_part1", "kind": "official_registry", "pages": 350, "data_period": "2025-06",
        "url": PDF_BASE + "tamil%20page1%20data_with%20date.pdf",
        "note": "Tamil Nadu clinical establishments registry, part 1. Text extraction reports "
             "'Bad block header in flate stream' (pdftotext). Re-extract and reconcile row counts before use."},
    "tamil page2_with_date.pdf": {
        "source_id": "mohfw_ce_part2", "kind": "official_registry", "pages": 367, "data_period": "2025-06",
        "url": PDF_BASE + "tamil%20page2_with_date.pdf",
        "note": "Tamil Nadu clinical establishments registry, part 2."},
    "tamil page3_with_date.pdf": {
        "source_id": "mohfw_ce_part3", "kind": "official_registry", "pages": 694, "data_period": "2025-06",
        "url": PDF_BASE + "tamil%20page3_with_date.pdf",
        "note": "Tamil Nadu clinical establishments registry, part 3."},
    "tamil page4_with_date.pdf": {
        "source_id": "mohfw_ce_part4", "kind": "official_registry", "pages": 1027, "data_period": "2025-06",
        "url": PDF_BASE + "tamil%20page4_with_date.pdf",
        "note": "Tamil Nadu clinical establishments registry, part 4."},
    "tamil page5_with_date.pdf": {
        "source_id": "mohfw_ce_part5", "kind": "official_registry", "pages": 150, "data_period": "2025-06",
        "url": PDF_BASE + "tamil%20page5_with_date.pdf",
        "note": "Tamil Nadu clinical establishments registry, part 5."},
    "tamil page6_with_date.pdf": {
        "source_id": "mohfw_ce_part6", "kind": "official_registry", "pages": 115, "data_period": "2025-06",
        "url": PDF_BASE + "tamil%20page6_with_date.pdf",
        "note": "Tamil Nadu clinical establishments registry, part 6."},
}
PDF_TOTAL_PAGES = 2703  # 350+367+694+1027+150+115


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def csv_stats(path: Path) -> dict:
    text = path.read_bytes().decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    codes = [r.get("entity_code", "") for r in rows]
    dup_codes = sorted({c for c in codes if c and codes.count(c) > 1})
    header = list(rows[0].keys()) if rows else []
    return {"records": len(rows), "columns": len(header), "duplicate_entity_codes": dup_codes,
            "header": header}


def main() -> int:
    errors: list[str] = []
    files = []
    present = {p.name for p in RAW.iterdir() if p.is_file()} - {"manifest.json"}
    for name in sorted(set(SOURCES) | present):
        if name not in SOURCES:
            errors.append(f"unexpected file in raw/: {name}")
            continue
        path = RAW / name
        if not path.exists():
            errors.append(f"missing file: {name}")
            continue
        meta = SOURCES[name]
        entry = {
            "filename": name,
            "source_id": meta["source_id"],
            "source_kind": meta["kind"],
            "source_url": meta["url"],
            "bytes": path.stat().st_size,
            "sha256": sha256(path),
            "retrieved_at": RETRIEVED_ON,
            "source_data_period": meta["data_period"],
            "access_terms": "UNKNOWN: redistribution terms not verified",
            "notes": meta["note"],
        }
        if name.endswith(".csv"):
            stats = csv_stats(path)
            entry.update(records=stats["records"], columns=stats["columns"],
                         duplicate_entity_codes=stats["duplicate_entity_codes"])
            if stats["records"] != meta["records"]:
                errors.append(f"{name}: expected {meta['records']} records, found {stats['records']}")
        else:
            pages = len(PdfReader(str(path)).pages)
            entry["pages"] = pages
            if pages != meta["pages"]:
                errors.append(f"{name}: expected {meta['pages']} pages, found {pages}")
        files.append(entry)

    total_pages = sum(f.get("pages", 0) for f in files)
    if total_pages != PDF_TOTAL_PAGES:
        errors.append(f"PDF page total {total_pages} != {PDF_TOTAL_PAGES}")
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1

    manifest = {
        "manifest_version": "1",
        "dataset_scope": "Tamil Nadu statewide raw sources (2.0 static knowledge base input)",
        "raw_policy": "Files are immutable. Do not edit; add a new snapshot directory for new downloads.",
        "date_semantics": "retrieved_at is the owner download date. source_data_period is the data-as-of month "
                          "printed in the source. Neither is the current operating date.",
        "totals": {"files": len(files), "csv_records": sum(f.get("records", 0) for f in files),
                   "pdf_pages": total_pages},
        "files": files,
    }
    OUT.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {OUT.relative_to(ROOT)} with {len(files)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
