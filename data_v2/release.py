"""Build the demo-001 statewide hospital release from the raw inputs (data contract sections 5-7).

Everything here is derived from one in-memory set of canonical records:
- ``tamil_nadu_hospitals.json``: validated against ``contracts/v2/dataset.schema.json``. Holds the
  CMCHIS hospitals, with registry claims attached where a registry record matched one of them.
  Evidence rows in this file are the ones referenced by exported records.
- ``tamil_nadu_hospitals.db``: normalized SQLite (see ``data_v2.release_db``). Holds everything,
  including registry-only facilities and one link row per registry record.
- ``tamil_nadu_hospitals.csv``: flat projection, one row per canonical hospital.
- ``data_quality_report.md`` and ``manifest.json``.

Labels: demo and prototype only. No clinical or operational review exists for this build, no live
availability is asserted, and ``referral_eligible_demo`` is a directory flag, not clinical approval.
"""

from __future__ import annotations

import csv
import io
import json
import shutil
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from data_v2.csv_sources import (
    _CSV_FILES,
    RAW_DIR,
    REPO_ROOT,
    CsvReleaseParts,
    build_csv_parts,
    load_manifest_entries,
    parse_nk48,
    parse_speciality,
    parse_tpa,
    sha256_file,
)
from data_v2.districts import OFFICIAL_DISTRICTS
from data_v2.pdf_registry import PartExtraction, RegistryRecord, extract_part
from data_v2.registry_link import (
    RegistryLink,
    attach_registry_claims,
    link_registry,
    referral_eligible,
)
from data_v2.release_validation import scrub_contact_numbers

DATASET_VERSION = "demo-001"
SCHEMA_VERSION = "2.0.0"
DEFAULT_GENERATED_AT = "2026-12-19T00:00:00Z"
RELEASE_DIR = REPO_ROOT / "data" / "statewide" / "releases" / DATASET_VERSION
SCHEMA_PATH = REPO_ROOT / "contracts" / "v2" / "dataset.schema.json"
ASSETS = {
    "json": "tamil_nadu_hospitals.json",
    "db": "tamil_nadu_hospitals.db",
    "csv": "tamil_nadu_hospitals.csv",
    "schema": "dataset.schema.json",
    "report": "data_quality_report.md",
    "manifest": "manifest.json",
}
PDF_PART_PREFIX = "mohfw_ce_part"
# Redistribution status per raw source, as recorded in docs/v2/10_DATA_LICENCES.md (checked
# 2026-12-19). Every source is UNKNOWN there, so public distribution is blocked.
SOURCE_REDISTRIBUTION_STATUS: dict[str, str] = {
    "cmchis_nk48_csv": "UNKNOWN",
    "cmchis_speciality_csv": "UNKNOWN",
    "cmchis_empanelment_csv": "UNKNOWN",
    "mohfw_ce_part1": "UNKNOWN",
    "mohfw_ce_part2": "UNKNOWN",
    "mohfw_ce_part3": "UNKNOWN",
    "mohfw_ce_part4": "UNKNOWN",
    "mohfw_ce_part5": "UNKNOWN",
    "mohfw_ce_part6": "UNKNOWN",
}
PUBLIC_DISTRIBUTION_STATUSES = frozenset({"permitted", "permitted with attribution"})
DEMO_LABEL = (
    "DEMO / PROTOTYPE. No clinical or operational reviewer exists for this build. "
    "Not clinical approval. No live availability, bed vacancy, stock or on-duty staff is asserted."
)

# Data contract section 4: suggested initial catalog. Definitions only, no hospital is credited.
_CATALOG: tuple[tuple[str, str], ...] = (
    ("emergency", "emergency_department"), ("emergency", "trauma_care"),
    ("emergency", "resuscitation"), ("emergency", "emergency_surgery"),
    ("emergency", "ambulance_service"), ("emergency", "interhospital_transfer"),
    ("equipment", "ct"), ("equipment", "mri"), ("equipment", "xray"),
    ("equipment", "ultrasound"), ("equipment", "ventilator"), ("equipment", "defibrillator"),
    ("equipment", "patient_monitor"), ("equipment", "ecg"), ("equipment", "dialysis_machine"),
    ("equipment", "cath_lab"), ("equipment", "ct_angiography"), ("equipment", "c_arm"),
    ("equipment", "oxygen_supply"),
    ("infrastructure", "icu"), ("infrastructure", "nicu"), ("infrastructure", "picu"),
    ("infrastructure", "operating_theatre"), ("infrastructure", "emergency_ward"),
    ("infrastructure", "burns_unit"), ("infrastructure", "isolation_ward"),
    ("infrastructure", "laboratory"), ("infrastructure", "oxygen_infrastructure"),
    ("blood_service", "blood_bank"), ("blood_service", "blood_storage"),
    ("blood_service", "component_separation"),
    ("specialty", "anaesthesia"), ("specialty", "emergency_medicine"),
    ("specialty", "critical_care"),
)
_LABEL_OVERRIDES = {"ct": "CT", "mri": "MRI", "xray": "X-ray", "ecg": "ECG", "icu": "ICU",
                    "nicu": "NICU", "picu": "PICU", "c_arm": "C-arm",
                    "ct_angiography": "CT angiography"}


def capability_catalog() -> list[dict[str, Any]]:
    rows = []
    for category, code in _CATALOG:
        label = _LABEL_OVERRIDES.get(code, code.replace("_", " ").capitalize())
        rows.append(
            {
                "capability_code": code,
                "label": label,
                "category": category,
                "unit": None,
                "description": (
                    f"Catalog term '{label}'. Definition only: demo-001 records no hospital "
                    "capability of this type because no evidence was extracted."
                ),
            }
        )
    return sorted(rows, key=lambda r: r["capability_code"])


@dataclass
class RegistryParts:
    sources: list[dict[str, Any]]
    records: list[RegistryRecord]
    source_for_part: dict[int, str]
    retrieved_for_source: dict[str, str]
    extractions: list[PartExtraction]


def _extract_job(job: tuple[str, int]) -> PartExtraction:
    path, part = job
    return extract_part(Path(path), part)


def load_registry(raw_dir: Path) -> RegistryParts:
    """Verify the six registry PDFs against the raw manifest, then extract them.

    Parts are extracted in parallel processes (one per PDF) and returned in part order, so the
    result does not depend on scheduling.
    """
    entries = load_manifest_entries(raw_dir)
    pdf_entries = sorted(
        (e for e in entries.values() if e["filename"].lower().endswith(".pdf")),
        key=lambda e: e["source_id"],
    )
    sources: list[dict[str, Any]] = []
    source_for_part: dict[int, str] = {}
    retrieved: dict[str, str] = {}
    jobs: list[tuple[str, int]] = []
    for entry in pdf_entries:
        source_id = entry["source_id"]
        if not source_id.startswith(PDF_PART_PREFIX):
            raise ValueError(f"unexpected PDF source_id {source_id}")
        part = int(source_id[len(PDF_PART_PREFIX):])
        if sha256_file(raw_dir / entry["filename"]) != entry["sha256"]:
            raise ValueError(f"sha256 mismatch for {entry['filename']}")
        jobs.append((str(raw_dir / entry["filename"]), part))
        source_for_part[part] = source_id
        retrieved[source_id] = f"{entry['retrieved_at']}T00:00:00Z"
        sources.append(
            {
                "source_id": source_id,
                "source_name": (
                    f"Tamil Nadu clinical establishment registry, part {part} "
                    "(official registry extract; data as of 2025-06)"
                ),
                "filename": entry["filename"],
                "source_url": entry["source_url"],
                "sha256": entry["sha256"],
                "source_data_date": None,
                "source_data_period": entry["source_data_period"],
                "retrieved_at": retrieved[source_id],
                "access_terms": entry["access_terms"],
                "source_kind": "official_registry",
            }
        )
    with ProcessPoolExecutor(max_workers=max(1, len(jobs))) as pool:
        extractions = list(pool.map(_extract_job, jobs))
    for entry, extraction in zip(pdf_entries, extractions, strict=True):
        if extraction.pages != entry["pages"]:
            raise ValueError(f"{entry['filename']}: page count {extraction.pages} != manifest")
    records = [record for extraction in extractions for record in extraction.records]
    return RegistryParts(sources, records, source_for_part, retrieved, extractions)


def _district_counts(raw_dir: Path) -> dict[str, Counter[str]]:
    """Raw CSV rows per district, including the excluded row (counted under its district)."""
    counts: dict[str, Counter[str]] = {"nk48": Counter(), "speciality": Counter(), "tpa": Counter()}
    parsed = {
        "nk48": parse_nk48(raw_dir / _CSV_FILES["nk48"][0]),
        "speciality": parse_speciality(raw_dir / _CSV_FILES["speciality"][0]),
        "tpa": parse_tpa(raw_dir / _CSV_FILES["tpa"][0]),
    }
    for key, rows in parsed.items():
        for row in rows:
            counts[key][row.district or "unresolved"] += 1
    return counts


def _scrub_addresses(
    hospitals: list[dict[str, Any]],
    evidence_rows: list[dict[str, Any]],
    infos: list[dict[str, Any]],
) -> int:
    """Remove phone-like numbers from address text before export (count returned)."""
    total = 0
    for h in hospitals:
        if h["address"]:
            h["address"], n = scrub_contact_numbers(h["address"])
            total += n
    for e in evidence_rows:
        e["claim"], n = scrub_contact_numbers(e["claim"])
        total += n
    for info in infos:
        info["address"], n = scrub_contact_numbers(info["address"])
        total += n
    return total


@dataclass
class ReleaseData:
    scrubbed_numbers: int
    generated_at: str
    sources: list[dict[str, Any]]
    evidence_all: list[dict[str, Any]]
    evidence_export: list[dict[str, Any]]
    catalog: list[dict[str, Any]]
    hospitals: list[dict[str, Any]]
    identity_review: list[dict[str, Any]]
    link: RegistryLink
    excluded_rows: list[dict[str, Any]]
    csv_stats: dict[str, Any]
    registry: RegistryParts
    raw_row_counts: dict[str, Counter[str]]

    def document(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "dataset_version": DATASET_VERSION,
            "generated_at": self.generated_at,
            "source_cutoff": None,
            "state": "Tamil Nadu",
            "demo": True,
            "synthetic": False,
            "sources": self.sources,
            "evidence": self.evidence_export,
            "capability_catalog": self.catalog,
            "hospitals": self.hospitals,
            "blood_centres": [],
            "identity_review": self.identity_review,
        }


def _referenced_evidence_ids(hospitals: list[dict[str, Any]]) -> set[str]:
    ids: set[str] = set()
    for h in hospitals:
        ids.update(h["evidence_ids"])
        for fe in h["field_evidence"]:
            ids.update(fe["evidence_ids"])
        for ext in h["external_ids"]:
            ids.update(ext["evidence_ids"])
        for des in h["designations"]:
            ids.update(des["evidence_ids"])
        for spec in h["scheme_specialties"]:
            ids.update(spec["evidence_ids"])
    return ids


def build_release(raw_dir: Path = RAW_DIR, generated_at: str = DEFAULT_GENERATED_AT) -> ReleaseData:
    csv_parts: CsvReleaseParts = build_csv_parts(raw_dir)
    registry = load_registry(raw_dir)
    link = link_registry(
        csv_parts.hospitals, registry.records, registry.source_for_part, registry.retrieved_for_source
    )
    by_id = {h["hospital_id"]: h for h in csv_parts.hospitals}
    for hospital_id, infos in link.matches.items():
        attach_registry_claims(by_id[hospital_id], infos)
    hospitals = sorted(csv_parts.hospitals, key=lambda h: h["hospital_id"])
    identity_review = sorted(
        [*csv_parts.identity_review, *link.review_entries], key=lambda r: r["review_id"]
    )
    evidence_all = sorted(
        [*csv_parts.evidence, *link.evidence_rows], key=lambda e: e["evidence_id"]
    )
    scrubbed = _scrub_addresses(hospitals, evidence_all, link.infos)
    referenced = _referenced_evidence_ids(hospitals)
    evidence_export = [e for e in evidence_all if e["evidence_id"] in referenced]
    sources = sorted(
        [*csv_parts.sources, *registry.sources], key=lambda s: s["source_id"]
    )
    return ReleaseData(
        scrubbed_numbers=scrubbed,
        generated_at=generated_at,
        sources=sources,
        evidence_all=evidence_all,
        evidence_export=evidence_export,
        catalog=capability_catalog(),
        hospitals=hospitals,
        identity_review=identity_review,
        link=link,
        excluded_rows=csv_parts.excluded_rows,
        csv_stats=csv_parts.stats,
        registry=registry,
        raw_row_counts=_district_counts(raw_dir),
    )


# ---------------------------------------------------------------------------
# Writers
# ---------------------------------------------------------------------------


def dumps_json(document: dict[str, Any]) -> str:
    """Compact, key order as built (deterministic). Compact keeps the export under 40 MB."""
    return json.dumps(document, ensure_ascii=False, separators=(",", ":")) + "\n"


CSV_COLUMNS = (
    "hospital_id", "name_en", "name_ta", "alternate_names", "district", "address", "pincode",
    "lat", "lon", "coordinate_source", "coordinates_verified", "ownership", "facility_type",
    "facility_type_raw", "speciality_type", "system_of_medicine", "registration_status",
    "registration_applied_date", "operational_status", "identity_match_status",
    "referral_eligible_demo", "scheme_specialties_listed_true", "designations", "external_ids",
    "evidence_ids", "conflicting_fields", "missing_fields", "total_beds",
)


def csv_text(data: ReleaseData) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for h in data.hospitals:
        coords = h["coordinates"]
        listed = sorted({s["source_flag"] for s in h["scheme_specialties"] if s["listed"]})
        writer.writerow(
            [
                h["hospital_id"], h["name"]["en"], h["name"]["ta"] or "",
                _json(h["alternate_names"]), h["district"] or "", h["address"] or "",
                h["pincode"] or "", "" if coords is None else coords["lat"],
                "" if coords is None else coords["lon"], h["coordinate_source"] or "",
                str(h["coordinates_verified"]).lower(), h["ownership"], h["facility_type"],
                h["facility_type_raw"] or "", h["speciality_type"], h["system_of_medicine"],
                h["registration_status"], h["registration_applied_date"] or "",
                h["operational_status"], h["identity_match_status"],
                int(referral_eligible(h)), _json(listed), _json(h["designations"]),
                _json(h["external_ids"]), _json(h["evidence_ids"]),
                _json(h["conflicting_fields"]), _json(h["missing_fields"]),
                "" if h["total_beds"] is None else h["total_beds"],
            ]
        )
    return buffer.getvalue()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def district_rows(data: ReleaseData) -> list[dict[str, Any]]:
    """One row per official district, plus an 'unresolved' row when any record lacks one."""
    by_id = {h["hospital_id"]: h for h in data.hospitals}
    rows: dict[str, dict[str, Any]] = {}

    def row(name: str) -> dict[str, Any]:
        return rows.setdefault(name, {
            "district": name, "source_rows": 0, "source_rows_nk48": 0,
            "source_rows_speciality": 0, "source_rows_tpa": 0, "facilities": 0,
            "coords": 0, "facility_type_known": 0, "ownership_known": 0,
            "speciality_known": 0, "address": 0, "pincode": 0, "registration_known": 0,
            "registry_matched_records": 0, "hospitals_with_registry": 0,
            "identity_reviews_csv": 0, "identity_reviews_registry": 0,
            "registry_facilities": 0, "registry_facilities_hospital_type": 0,
            "registry_rows_by_address": 0,
        })

    for name in (*OFFICIAL_DISTRICTS, "unresolved"):
        row(name)
    for key, counter in data.raw_row_counts.items():
        for name, count in counter.items():
            target = row(name)
            target["source_rows"] += count
            target[f"source_rows_{key}"] += count
    for h in data.hospitals:
        target = row(h["district"] or "unresolved")
        target["facilities"] += 1
        target["coords"] += h["coordinates"] is not None
        target["facility_type_known"] += h["facility_type"] != "unknown"
        target["ownership_known"] += h["ownership"] != "unknown"
        target["speciality_known"] += h["speciality_type"] != "unknown"
        target["address"] += h["address"] is not None
        target["pincode"] += h["pincode"] is not None
        target["registration_known"] += h["registration_status"] != "unknown"
        if h["hospital_id"] in data.link.matches:
            target["hospitals_with_registry"] += 1
            target["registry_matched_records"] += len(data.link.matches[h["hospital_id"]])
    for review in data.identity_review:
        if review["review_id"].startswith("idrev-reg-"):
            info = next(
                i for i in data.link.infos if i["record_id"] == review["source_record_id"]
            )
            row(info["district"] or "unresolved")["identity_reviews_registry"] += 1
        else:
            hid = review["candidate_hospital_ids"][0]
            row(by_id[hid]["district"] or "unresolved")["identity_reviews_csv"] += 1
    for info in data.link.infos:
        row(info["district"] or "unresolved")["registry_rows_by_address"] += 1
    for facility in data.link.facilities:
        target = row(facility["district"] or "unresolved")
        target["registry_facilities"] += 1
        target["registry_facilities_hospital_type"] += int(facility["is_hospital"])
    ordered = [rows[name] for name in OFFICIAL_DISTRICTS]
    if rows["unresolved"]["source_rows"] or rows["unresolved"]["facilities"] or \
            rows["unresolved"]["registry_rows_by_address"]:
        ordered.append(rows["unresolved"])
    return ordered


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "n/a"


def district_coverage_table(data: ReleaseData) -> list[str]:
    lines = [
        "| District | Source rows (NK-48 / speciality / TPA) | Canonical facilities | Coordinate coverage | Facility type known | Registry records matched | Hospitals with registry claims | Identity reviews (CSV / registry) | Registry-only facilities (DB) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in district_rows(data):
        lines.append(
            f"| {r['district']} | {r['source_rows']} ({r['source_rows_nk48']} / "
            f"{r['source_rows_speciality']} / {r['source_rows_tpa']}) | {r['facilities']} | "
            f"{r['coords']} ({_pct(r['coords'], r['facilities'])}) | "
            f"{r['facility_type_known']} ({_pct(r['facility_type_known'], r['facilities'])}) | "
            f"{r['registry_matched_records']} | {r['hospitals_with_registry']} | "
            f"{r['identity_reviews_csv']} / {r['identity_reviews_registry']} | "
            f"{r['registry_facilities']} |"
        )
    return lines


def missing_rate_table(data: ReleaseData) -> list[str]:
    lines = [
        "| District | Facilities | No coordinates | No address | No PIN | Ownership unknown | Speciality type unknown | Registration unknown |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in district_rows(data):
        n = r["facilities"]
        lines.append(
            f"| {r['district']} | {n} | {_pct(n - r['coords'], n)} | "
            f"{_pct(n - r['address'], n)} | {_pct(n - r['pincode'], n)} | "
            f"{_pct(n - r['ownership_known'], n)} | {_pct(n - r['speciality_known'], n)} | "
            f"{_pct(n - r['registration_known'], n)} |"
        )
    return lines


def quality_report(data: ReleaseData, manifest_note: str) -> str:
    hospitals = data.hospitals
    total = len(hospitals)
    stats = data.csv_stats
    link = data.link.stats
    reviews_csv = sum(1 for r in data.identity_review if not r["review_id"].startswith("idrev-reg-"))
    reviews_reg = len(data.identity_review) - reviews_csv
    conflict_counts = Counter(c for h in hospitals for c in h["conflicting_fields"])
    field_counts = Counter(f for h in hospitals for f in h["missing_fields"])
    raw_rows = sum(stats["rows"].values())
    type_anomalies = Counter(
        i["type_text"] for i in data.link.infos if i["type_text"] not in ("Hospital", "Clinic", "Centre")
    )
    sector_anomalies = Counter(
        i["sector"] for i in data.link.infos if i["sector"] not in ("Private Sector", "Public Sector")
    )
    system_anomalies = Counter(
        i["system_raw"] for i in data.link.infos if i["system_raw"] not in ("Allopathic", "Ayush", "")
    )
    blank_type = sum(1 for i in data.link.infos if not i["type_text"])
    blank_names = [i["record_id"] for i in data.link.infos if not i["name"].strip()]
    rejected = stats["coordinates"]["rejected_by_reason"]
    excluded = [
        f"- source `{x['source_id']}` row {x['source_row_number']}: entity_code_raw "
        f"`{x['entity_code_raw']}`, reason `{x['reason']}`"
        for x in data.excluded_rows
    ]
    registry_quarantine = sum(len(p.quarantined) for p in data.registry.extractions)

    def listing(counter: Counter[str]) -> str:
        return ", ".join(f"`{k or '(blank)'}` x{v}" for k, v in sorted(counter.items())) or "none"

    lines = [
        "# Golden Hour v2 statewide hospital release demo-001: data quality report",
        "",
        f"> {DEMO_LABEL}",
        "",
        (f"- Dataset version: `{DATASET_VERSION}`; schema version `{SCHEMA_VERSION}`; "
        f"generated_at `{data.generated_at}` (UTC)."),
        ("- Source cutoff: not confirmed for the CSV exports (the manifest gives no data-as-of "
        "date). Registry data is as of 2025-06 per the printed source period. Retrieval date is "
        "not a data date."),
        f"- {manifest_note}",
        "",
        "## 1. Summary counts",
        "",
        "| Item | Count |",
        "|---|---:|",
        f"| CSV source rows (NK-48 + speciality + TPA) | {raw_rows} |",
        f"| CSV rows excluded (invalid entity_code) | {len(data.excluded_rows)} |",
        f"| CSV entity codes (valid, trimmed) | {stats['entity_codes_valid']} |",
        f"| Canonical CSV hospitals (JSON `hospitals`) | {total} |",
        (f"| Canonical hospitals with identity resolved | "
        f"{sum(1 for h in hospitals if h['identity_match_status'] == 'resolved')} |"),
        f"| Registry records extracted (6 parts) | {link['registry_records']} |",
        f"| Registry records matched to a CSV hospital (claims only) | {link['matched']} |",
        f"| Registry records ambiguous (identity review, not merged) | {link['ambiguous']} |",
        f"| Registry records unmatched (registry-only facility, DB) | {link['unmatched']} |",
        f"| Hospitals carrying registry claims | {link['hospitals_with_registry_claims']} |",
        f"| Identity review entries pending (CSV / registry) | {reviews_csv} / {reviews_reg} |",
        (f"| Hospitals flagged `referral_eligible_demo` | "
        f"{sum(1 for h in hospitals if referral_eligible(h))} |"),
        (f"| Phone-like numbers removed from address/claim text before export | "
        f"{data.scrubbed_numbers} |"),
        (f"| Evidence rows in DB (all) / JSON (referenced) | {len(data.evidence_all)} / "
        f"{len(data.evidence_export)} |"),
        "",
        "Unmatched registry records by reason: "
        + ", ".join(f"`{k}` {v}" for k, v in link["unmatched_by_reason"].items())
        + ".",
        "",
        ("Registry linkage rule: same normalized name (district words and `TN` removed), same "
        "district (from the address text against the 38 official names and registry-only "
        "spellings), and PIN agreement when both sides have one. Several compatible candidates, "
        "or a candidate still under identity review, go to identity review. No merge is made on "
        "registry data."),
        "",
        "## 2. Coverage by district (38 official districts)",
        "",
        ("Source rows count raw CSV rows, including the excluded row. Registry counts use the "
        "district read from the address. Coordinates come only from NK-48 rows. Facility type "
        "comes only from source text."),
        "",
        *district_coverage_table(data),
        "",
        "## 3. Missing-field rates by district",
        "",
        "Percent of canonical CSV hospitals in the district with the field unknown or absent.",
        "",
        *missing_rate_table(data),
        "",
        "Missing-field counts across all canonical hospitals (from `missing_fields`):",
        "",
        "| Field | Hospitals missing |",
        "|---|---:|",
        *[f"| {k} | {v} |" for k, v in sorted(field_counts.items())],
        "",
        ("Always missing in demo-001 (no source supports them): taluk, city, locality, "
        "district code, entrance coordinates, operational status, contacts, emergency phone, beds, "
        "ICU/NICU/PICU and operating theatre counts, schedules and capabilities."),
        "",
        "## 4. Conflicts",
        "",
        "| Conflicting field | Hospitals |",
        "|---|---:|",
        *[f"| {k} | {v} |" for k, v in sorted(conflict_counts.items())],
        "",
        ("Conflicts are kept, not resolved. Speciality flags are scheme listings, not capability "
        "evidence."),
        "",
        "## 5. Extraction failures, exclusions and anomalies",
        "",
        (f"- Registry extraction quarantine: {registry_quarantine} rows (serial continuity holds "
        "in every part)."),
        (f"- Registry records with a blank name: {len(blank_names)} "
        f"({', '.join(f'`{b}`' for b in blank_names)}). Kept as unmatched facilities; not guessed."),
        ("- Registry values outside the expected vocabulary (likely PDF text-run errors, kept as "
        f"printed). Type: {listing(type_anomalies)}. Sector: {listing(sector_anomalies)}. "
        f"System of medicine: {listing(system_anomalies)}. Blank type of establishment on "
        f"{blank_type} records; these map to `unknown`."),
        (f"- Registry names containing a standalone ` @ ` are kept as printed: "
        f"{sum(1 for i in data.link.infos if ' @ ' in i['name'])} records."),
        (f"- Registry PIN: {link['registry_pincode_derived']} records have a PIN. The printed "
        "`607 001` spacing is read by the release. The address field is the least certain "
        "registry field."),
        (f"- Registry district unresolved from address: {link['registry_district_unresolved']} "
        "records (kept as `unresolved`; no district name, or several conflicting ones)."),
        (f"- Phone-like numbers removed from address text before export: {data.scrubbed_numbers} "
        "(a hospital landline inside a TPA address and a landline inside a registry address). "
        "The raw source files are unchanged."),
        f"- CSV coordinates rejected: {sum(rejected.values())} rows. By reason: "
        + ", ".join(f"`{k}` {v}" for k, v in rejected.items())
        + ".",
        (f"- CSV coordinates accepted after cleanup (hemisphere/trailing artefact): "
        f"{stats['coordinates']['accepted_after_cleanup']}."),
        "- Excluded CSV rows (kept for audit in the source files, absent from hospitals):",
        *(excluded or ["- none"]),
        "",
        "## 6. Known limitations",
        "",
        ("1. Prototype only. No clinical or operational reviewer. Nothing here is clinical "
        "approval, and `referral_eligible_demo` is a directory flag for the demo engine only."),
        ("2. No live operational data: no bed vacancy, blood stock, on-duty staff, outages or "
        "acceptance. `availability` is empty by contract. Bed totals are not in the sources."),
        ("3. Identity merges rest on entity code plus normalized name plus district (CSV) and name "
        "plus district plus PIN (registry). No address check is possible for most CSV rows, so "
        "branch identity is not confirmed."),
        (f"4. Coordinates exist only for NK-48 rows and are not independently verified. The "
        f"{stats['coordinates']['accepted']} accepted are source claims; "
        "`coordinates_verified` is false throughout."),
        (f"5. Registry district could not be read for {link['registry_district_unresolved']} of "
        f"{link['registry_records']} records, so they cannot be matched to a CSV hospital. "
        "Registry match counts are a lower bound and vary by district."),
        ("6. Registry extraction is from PDF text. Row boundaries can be off by one line, so "
        "addresses can be wrong. Some type/system/sector values are PDF artefacts (kept as printed)."),
        ("7. Scheme specialty flags are listings from two schemes. False means not listed in that "
        "source, not absence of service."),
        ("8. Source redistribution terms are `UNKNOWN` in the raw manifest for every file. The "
        "release does not assert any licence."),
        ("9. Registry-only facilities (clinics, labs, diagnostic centres and unmatched hospitals) "
        "are only in the SQLite release, because the JSON schema has no place for them. They "
        "are never referral targets."),
        ("10. No blood centres, schedules or capability evidence were available; those tables are "
        "empty by design."),
        "",
    ]
    return "\n".join(lines)


def distribution_gate(statuses: dict[str, str], source_ids: list[str]) -> dict[str, Any]:
    """Decide whether the release may be distributed publicly.

    Public distribution is allowed only if every source in ``source_ids`` has a status in
    ``PUBLIC_DISTRIBUTION_STATUSES``. A source with no status counts as blocking.
    Returns ``public_distribution_allowed`` and the sorted ``blocking_sources`` list.
    """
    blocking = sorted(
        source_id for source_id in source_ids
        if statuses.get(source_id) not in PUBLIC_DISTRIBUTION_STATUSES
    )
    return {
        "public_distribution_allowed": not blocking,
        "blocking_sources": blocking,
    }


def manifest(
    data: ReleaseData,
    assets: dict[str, Path],
    demo_checks: dict[str, Any],
    db_counts: dict[str, int],
) -> dict[str, Any]:
    entries = []
    for role, path in sorted(assets.items()):
        entries.append(
            {
                "role": role,
                "name": path.name,
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )
    gate = distribution_gate(SOURCE_REDISTRIBUTION_STATUS, sorted(SOURCE_REDISTRIBUTION_STATUS))
    return {
        "manifest_version": "1",
        "dataset_version": DATASET_VERSION,
        "schema_version": SCHEMA_VERSION,
        "generated_at": data.generated_at,
        "source_cutoff": None,
        "state": "Tamil Nadu",
        "demo": True,
        "synthetic": False,
        "label": DEMO_LABEL,
        "public_distribution_allowed": gate["public_distribution_allowed"],
        "blocking_sources": gate["blocking_sources"],
        "counts": {
            "sources": len(data.sources),
            "evidence_db": len(data.evidence_all),
            "evidence_json": len(data.evidence_export),
            "hospitals": len(data.hospitals),
            "capability_catalog": len(data.catalog),
            "blood_centres": 0,
            "identity_review": len(data.identity_review),
            "registry_records": data.link.stats["registry_records"],
            "registry_matched": data.link.stats["matched"],
            "registry_ambiguous": data.link.stats["ambiguous"],
            "registry_unmatched": data.link.stats["unmatched"],
            "registry_facilities_db": len(data.link.facilities),
            "csv_excluded_rows": len(data.excluded_rows),
        },
        "checks": demo_checks,
        "sqlite_row_counts": dict(sorted(db_counts.items())),
        "assets": entries,
    }


def write_release(
    data: ReleaseData, out_dir: Path = RELEASE_DIR, *, validate_schema: bool = True
) -> dict[str, Any]:
    """Write every asset into ``out_dir``. Raises on any failed check.

    Reference, SQLite and contact-pattern checks always run. The JSON Schema pass (about 30 s)
    runs when ``validate_schema`` is true; callers that validate the written JSON themselves can
    turn it off to avoid doing it twice. Returns the manifest document (also written to
    ``manifest.json``).
    """
    from data_v2.release_db import write_db
    from data_v2.release_validation import (
        check_database,
        contact_hits,
        db_contact_hits,
        reference_problems,
        validate_document,
    )

    document = data.document()
    if validate_schema:
        validate_document(document)
    problems = reference_problems(document)
    if problems:
        raise ValueError(f"{len(problems)} reference problem(s), first: {problems[:5]}")

    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {role: out_dir / name for role, name in ASSETS.items()}
    paths["json"].write_text(dumps_json(document), encoding="utf-8", newline="\n")
    db_counts = write_db(paths["db"], data)
    db_check = check_database(paths["db"])
    if db_check["foreign_key_violations"] or db_check["integrity_check"] != ["ok"]:
        raise ValueError(f"sqlite checks failed: {db_check}")
    paths["csv"].write_text(csv_text(data), encoding="utf-8", newline="")
    shutil.copyfile(SCHEMA_PATH, paths["schema"])
    report_note = (
        f"Build: scripts/v2/build_statewide_release.py, generated_at {data.generated_at}. "
        f"Dataset {DATASET_VERSION} is a demo release."
    )
    paths["report"].write_text(quality_report(data, report_note), encoding="utf-8", newline="\n")

    leaks: list[str] = []
    for role in ("json", "csv", "report"):
        leaks += [f"{role}: {hit}" for hit in contact_hits(paths[role].read_text(encoding="utf-8"))]
    leaks += db_contact_hits(paths["db"])
    if leaks:
        raise ValueError(f"contact-pattern hits in release outputs: {leaks[:10]}")

    checks = {
        "json_schema_validated_with_format_checking": bool(validate_schema),
        "reference_problems": 0,
        "sqlite_foreign_key_violations": db_check["foreign_key_violations"],
        "sqlite_integrity_check": db_check["integrity_check"],
        "contact_pattern_hits": 0,
    }
    manifest_doc = manifest(
        data, {role: path for role, path in paths.items() if role != "manifest"}, checks,
        db_counts,
    )
    paths["manifest"].write_text(
        json.dumps(manifest_doc, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
        encoding="utf-8", newline="\n",
    )
    return manifest_doc
