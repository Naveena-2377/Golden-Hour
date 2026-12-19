"""Update data/raw/manifest.json for M1 Phase 2 provenance (idempotent).

Adds the three new official PDFs (unchanged copies in data/raw/) and the
official NK48 directory API snapshot (unchanged raw JSON), records hashes,
pages/records, retrieval/publication dates and date-field semantics, and
registers derived/curated artifacts with their SHA-256 digests.

Run from the repository root: python scripts/update_manifest_phase2.py
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "data" / "raw" / "manifest.json"

NEW_DOCUMENTS: list[dict[str, Any]] = [
    {
        "key": "go46_2022",
        "source_id": 10,
        "category": "trauma_registry_and_orders",
        "raw_path": "data/raw/trauma_orders/hfw_e_46_2022.pdf",
        "original_filename": "hfw_e_46_2022.pdf",
        "title": "G.O.(Ms) No.46 - Nammai Kaakkum 48 (NK48) process flow, guidelines, logo and boards for Nammai Kaakkum 48 empanelled hospitals",
        "publisher": "Health and Family Welfare (EAPI-1) Department, Government of Tamil Nadu",
        "reference": "G.O.(Ms)No.46 dated 03.02.2022 (Thiruvalluvar Aandu 2053, Pilava, Thai-21)",
        "document_date": "2022-02-03",
        "pdf_creation_date": "",
        "pdf_author": "",
        "pdf_title": "",
        "retrieved_on": "2026-12-19",
        "bytes": 687458,
        "pages": 13,
        "sha256": "966e91e1751afb04219e1229701a46bbe152d7dac60c40df159a9fb0d3c0a945",
        "relevant_pages": [
            "pp.1-3 order/abstract and scheme context (Innuyir Kappom Thittam - Nammai Kaakkum 48)",
            "pp.4-13 process flow/guidelines/logo-and-board orders; includes aggregate empanelled-hospital counts by level and directorate from OCR (does not individually list every facility)"
        ],
        "extraction_and_ocr": "PDF copied byte-for-byte (SHA-256 verified). Text/OCR inspected; scheme/process/guidelines confirmed, empanelled counts are aggregate (IK-NK48 total 609: Level 1 21 Govt + 45 Pvt; Level 2 39 Govt + 146 Pvt; Level 3 147 Govt + 211 Pvt per OCR), not a facility roster. Scheme membership is not proof of current emergency capability or availability.",
        "source_url": "https://cms.tn.gov.in/cms_migrated/document/GO/hfw_e_46_2022.pdf",
        "db_source_name": "G.O.(Ms) No.46 - Nammai Kaakkum 48 (NK48) process flow, guidelines, logo and boards for Nammai Kaakkum 48 empanelled hospitals [G.O.(Ms)No.46 dated 03.02.2022]",
    },
    {
        "key": "fsr_nh4_2011",
        "source_id": 11,
        "category": "nhai_corridor_evidence",
        "raw_path": "data/raw/nhai/Feasibility_Report_1.pdf",
        "original_filename": "Feasibility Report (1).pdf",
        "title": "Feasibility Study Report: Six-laning of Poonamallee-Walajapet section of NH-4 (Executive Summary and report)",
        "publisher": "RITES Ltd for NHAI (RITES/HW/6682-30/FSR/Executive Summary, Revision 3)",
        "reference": "RITES/HW/6682-30/FSR/Executive Summary R3, February 2011; NH-4 Poonamallee-Walajapet six-laning Km 13.800-106.800 (93 km)",
        "document_date": "2011-02 (PDF metadata 2011-03-09/10)",
        "pdf_creation_date": "D:20110309181909-08'00'",
        "pdf_author": "Rawat",
        "pdf_title": "Microsoft Word - Seperators .doc",
        "retrieved_on": "2026-12-19",
        "bytes": 7132907,
        "pages": 242,
        "sha256": "72b55959f38df5ff39068a1788c4ecd8995ea3944761b9b4ddea54857834c298",
        "relevant_pages": [
            "Executive Summary pp.8-9: bypass lengths L42 26.40 km and L43 32.00 km",
            "p.26: chainage table 13.80-48.40, 48.40-74.80, 74.80-106.80 km (93 km total)",
            "pp.30-32: existing toll plazas at Km 37.800 and Km 104.900 (p.32 also notes 107.000)"
        ],
        "extraction_and_ocr": "Digital text extraction with PyMuPDF. Historical February 2011 feasibility report predating the RFP 2022-23 span (Km 13/800-107/091, 93.291 km); used as chainage-context evidence only, not as official current alignment or chainage.",
        "source_url": "https://nhai.gov.in/nhai/Doc/10Mar11/Feasibility%20Report.pdf",
        "db_source_name": "Feasibility Study Report: Six-laning of Poonamallee-Walajapet section of NH-4 (Executive Summary and report) [RITES/HW/6682-30/FSR/Executive Summary R3, February 2011]",
    },
    {
        "key": "eoi_ro_chennai_2018",
        "source_id": 12,
        "category": "nhai_corridor_evidence",
        "raw_path": "data/raw/nhai/2_EOI-HWNMini_Toilet_ROChennai__1_.pdf",
        "original_filename": "2_EOI-HWNMini_Toilet_ROChennai__1_.pdf",
        "title": "Expression of Interest (EOI)/Bid for Operation and Maintenance of facilities/amenities at toll plazas under Highway Nest (Mini) including toilets constructed under Swachh Bharat Mission, RO Chennai",
        "publisher": "National Highways Authority of India, Regional Office Chennai",
        "reference": "EOI 4th call dated/bid submission 11.05.2018; Annexure-A and Annexure-E toll plazas Poonamallee-Walajahapet Km 37/8 Sriperumbudur and Km 104/990 Chennasamudram",
        "document_date": "2018-05-11 (PDF metadata 2018-04-27)",
        "pdf_creation_date": "D:20180427123050",
        "pdf_author": "acer",
        "pdf_title": "",
        "retrieved_on": "2026-12-19",
        "bytes": 433264,
        "pages": 23,
        "sha256": "b7f4b6e521aaeec2f3e67e20b87ebf797307e0e1d4d2b979790ae939d9ab4125",
        "relevant_pages": [
            "p.12 Annexure-A",
            "p.18 Annexure-E: toll plazas Km 37/8 Sriperumbudur and Km 104/990 Chennasamudram"
        ],
        "extraction_and_ocr": "Digital text extraction with PyMuPDF. Historical 2018 EOI toll-plaza chainage (104.990) differs slightly from FSR (104.900) and RFP span; used as chainage-context evidence only, not as official current alignment or chainage.",
        "source_url": "https://nhai.gov.in/nhai/sites/default/files/tender/OtherDocuments/2_EOI-HWNMini_Toilet_ROChennai__1_.pdf",
        "db_source_name": "Expression of Interest (EOI)/Bid for O&M of facilities/amenities at toll plazas under Highway Nest (Mini), RO Chennai [EOI 4th call 11.05.2018; Annexure-A/E toll plazas Km 37/8 and Km 104/990]",
    },
    {
        "key": "nk48_directory_api",
        "source_id": 13,
        "category": "government_scheme_directory",
        "raw_path": "data/raw/nk48/nk48_hospitals_api_2026-12-19.json",
        "original_filename": "nk48_hospitals_api_2026-12-19.json",
        "title": "Tamil Nadu official NK48 (Nammai Kaakkum 48) empanelled hospitals directory API snapshot",
        "publisher": "Tamil Nadu Chief Minister's Comprehensive Health Insurance Scheme (CMCHIS) / NK48 portal API",
        "reference": "GET https://chtn.cmchistn.com/api/v1/nk48-hospitals/?json=true (HTTP 200); top-level count=773, table_headers, results; all rows created_on/updated_on 2026-06-25 12:31:23",
        "document_date": "API record created_on/updated_on 2026-06-25 12:31:23; snapshot retrieved 2026-12-19",
        "pdf_creation_date": None,
        "pdf_author": None,
        "pdf_title": None,
        "retrieved_on": "2026-12-19",
        "bytes": 243897,
        "pages": None,
        "records": 773,
        "sha256": "3099582bb13c6d0f33d192292da560d89539ebb13d0038568e6138ffba9a05e3",
        "relevant_pages": [
            "JSON results array: 773 rows (fields: id, s_no, tpa, entity_code, hospital_name, district, directorate, level, latitude, longitude, distance, created_on, updated_on)"
        ],
        "extraction_and_ocr": "Raw JSON API response preserved byte-for-byte (SHA-256 verified). Machine-derived audit files: data/raw/derived/nk48_hospitals_clean.csv (all 773 rows), nk48_excluded_rows.csv (rows excluded from active), nk48_anomaly_inventory.csv (flagged rows), nk48_active_candidates.csv (120 selected rows), nk48_selection_summary.json. Directory membership does not establish current emergency capability, availability, phone or clinical readiness.",
        "source_url": "https://chtn.cmchistn.com/api/v1/nk48-hospitals/?json=true",
        "db_source_name": "Tamil Nadu official NK48 (Nammai Kaakkum 48) empanelled hospitals directory API snapshot [773 rows; API created_on/updated_on 2026-06-25 12:31:23; retrieved 2026-12-19]",
    },
]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    manifest["schema"] = "golden-hour-m1-raw-manifest/1"
    manifest["generated_on"] = "2026-12-19"
    manifest["phase2_retrieval_date"] = "2026-12-19"
    manifest["date_semantics"] = {
        "retrieval_date": "2026-12-18: date Phase 1 user-supplied PDFs were recorded into data/raw (default for Phase 1 entries).",
        "phase2_retrieval_date": "2026-12-19: date the three additional official PDFs and the NK48 official directory API snapshot were retrieved/copied for M1 Phase 2.",
        "document_date": "Publication/issue date or issue reference of the source document (not retrieval or verification date).",
        "retrieved_on": "Date the raw copy/snapshot was saved into data/raw/.",
        "pdf_creation_date": "PDF file metadata creation timestamp where present; not necessarily publication date.",
        "source_date (hospitals.csv)": "Retrieval date of the primary evidence used for that draft row: 2026-12-18 for Phase 1 entities H001-H015, 2026-12-19 for new NK48-only rows H016-H120. It is NOT publication date, effective date or manual verification date; coordinate/phone verification remains pending (coords_checked=0, phone_verified=0).",
        "effective_on (designations.csv)": "Effective date of designation where stated by the source; left blank when the extracted source does not state it. Not a verification date.",
        "generated_on/built_on": "Date a derived artifact or curated draft was generated, not source publication or human verification.",
        "manual_verification_date": "Not recorded yet; human verification is pending and must be entered only after an actual map/phone check.",
        "note": "No publication date, effective date, retrieval date or verification date is fabricated or substituted for another.",
    }
    manifest["notes"] = [
        "Raw PDF copies and the NK48 JSON snapshot preserve exact source bytes (SHA-256 verified); originals remain untouched in the user Downloads directory or API source.",
        "Phase 1 user-supplied PDFs were recorded retrieved_on 2026-12-18; the three Phase 2 official PDFs and NK48 API snapshot were retrieved_on 2026-12-19 (see date_semantics).",
        "data/raw/osm is pre-existing OSM data and was not edited by M1.",
        "Derived CSV/JSON/GeoJSON files are machine extractions for audit and are not hand-edited raw sources.",
        "Source URLs are recorded in each document entry; Phase 1 source_url null means no URL was supplied at retrieval.",
    ]

    # Remove any existing entries with these keys/source_ids, then append cleanly.
    new_keys = {doc["key"] for doc in NEW_DOCUMENTS}
    new_ids = {doc["source_id"] for doc in NEW_DOCUMENTS}
    documents = [
        doc
        for doc in manifest.get("documents", [])
        if doc.get("key") not in new_keys and doc.get("source_id") not in new_ids
    ]
    for doc in NEW_DOCUMENTS:
        path = ROOT / doc["raw_path"]
        actual = sha256(path)
        if actual != doc["sha256"]:
            raise SystemExit(
                f"hash mismatch for {doc['raw_path']}: expected {doc['sha256']} got {actual}"
            )
        if path.stat().st_size != doc["bytes"]:
            raise SystemExit(
                f"size mismatch for {doc['raw_path']}: expected {doc['bytes']} got {path.stat().st_size}"
            )
        documents.append(doc)
    documents.sort(key=lambda item: item["source_id"])
    manifest["documents"] = documents

    # Update the existing curated draft source's description (key retained as
    # curated_draft so ingest finds the same source_id 9); keep Phase 1
    # retrieval_on 2026-12-18 and document Phase 2 additions separately.
    for entry in manifest.get("curated_sources", []):
        if entry.get("key") == "curated_draft":
            entry["name"] = (
                "Golden Hour M1 curated draft: Phase 1 TREval 2024-25 Annexure 1 + "
                "G.O.(Ms) No.443/55 (2020-2023) designations + OSM candidate coordinates (2026-12-18) "
                "expanded with Phase 2 official NK48 directory candidates and linked NK48 designations "
                "(retrieved 2026-12-19); UNVERIFIED draft (coords_checked=0, phone_verified=0)"
            )
            entry["notes"] = (
                "source_id 9 remains the curated_draft row used by ingest; row-level "
                "source_date and designation source fields carry the per-record evidence and retrieval dates."
            )

    derived_specs: list[dict[str, Any]] = [
        {
            "path": "data/raw/derived/nk48_hospitals_clean.csv",
            "source_key": "nk48_directory_api",
            "description": "All 773 NK48 directory rows with normalized district/ownership/level, parsed coordinates and validation flags/exclusion reasons; derived audit CSV, not hand-edited.",
            "rows": 773,
        },
        {
            "path": "data/raw/derived/nk48_excluded_rows.csv",
            "source_key": "nk48_directory_api",
            "description": "All NK48 rows excluded from the active candidate list (invalid coordinate, outside target districts, low precision, shared coordinate, far >45 km from district valid-coordinate median) with reasons.",
            "rows": 653,
        },
        {
            "path": "data/raw/derived/nk48_anomaly_inventory.csv",
            "source_key": "nk48_directory_api",
            "description": "NK48 rows with any validation anomaly (malformed/invalid/out-of-bounds coordinates, district whitespace/case/alias variants, duplicate entity_code H_21147 rows 453/454, shared identical coordinates, low precision, far-from-median, nearby-facility flags).",
        },
        {
            "path": "data/raw/derived/nk48_active_candidates.csv",
            "source_key": "nk48_directory_api",
            "description": "120 active NK48 candidate rows: valid coordinates in target districts, precision >=3 decimals both axes, not shared/identical coordinate, <=45 km from district valid-coordinate median; includes matched Phase 1 ids and new H016-H120 ids, corridor along/offset km, anomaly flags and notes.",
            "rows": 120,
        },
        {
            "path": "data/raw/derived/nk48_selection_summary.json",
            "source_key": "nk48_directory_api",
            "description": "Selection counts, cleaning rules, match map, held-out rows, invalid-coordinate rows and anomaly/hold inventories for reproducible NK48 curation.",
        },
        {
            "path": "data/raw/derived/phase1_hospitals.csv",
            "source_key": "curated_draft",
            "description": "Exact archive copy of Phase 1 data/curated/hospitals.csv (15 TAEI entities H001-H015) preserved before Phase 2 expansion.",
            "rows": 15,
        },
        {
            "path": "data/raw/derived/phase1_designations.csv",
            "source_key": "curated_draft",
            "description": "Exact archive copy of Phase 1 data/curated/designations.csv (15 TAEI designations) preserved before Phase 2 expansion.",
            "rows": 15,
        },
        {
            "path": "data/raw/derived/corridor_provisional_phase1.geojson",
            "source_key": "curated_draft",
            "description": "Exact archive copy of Phase 1 provisional data/curated/corridor.geojson (1,401 points; stored haversine length 97,112.8 m) before calibration.",
        },
        {
            "path": "data/raw/derived/corridor_osrm_provisional_raw.json",
            "source_key": "curated_draft",
            "description": "Cached Phase 1 OSRM route JSON between approximate geocoded endpoints used for the provisional geometry (root-cause evidence).",
        },
        {
            "path": "data/raw/derived/corridor_osrm_calibrated_raw.json",
            "source_key": "curated_draft",
            "description": "Cached local OSRM v5.26.0 MLD route JSON between NH-48 mainline endpoints near Maduravoyal and Walajapet (OSM Geofabrik Southern Zone 2026-12-16) used for calibrated draft corridor geometry; raw route not an official NHAI alignment.",
        },
        {
            "path": "data/raw/derived/m1_corridor_calibration.json",
            "source_key": "curated_draft",
            "description": "Corridor geometry root-cause investigation: before/after lengths in UTM 44N, independent anchor projections/residuals (PIM, toll plazas, FSR junction, endpoint), rejected synthetic stub record and decisions.",
        },
        {
            "path": "data/raw/derived/m1_osrm_reachability_phase2.json",
            "source_key": "curated_draft",
            "description": "Local OSRM car reachability evidence for all 120 draft hospitals: nearest 3 integer-km corridor points, route distance/duration; 360 routes requested/succeeded; 30-minute cut-off is an analysis proxy only, not clinical approval.",
            "hospitals": 120,
        },
        {
            "path": "data/raw/derived/treeval_2024_25_taei_inventory.csv",
            "source_key": "treeval_2024_25",
            "source_pages": "46-50",
            "description": "Machine-extracted TAEI centre inventory (111 rows) from TREval 2024-25 Annexure 1; derived artifact, not a hand-edited raw source.",
            "rows": 111,
        },
        {
            "path": "data/raw/derived/m1_osrm_reachability.json",
            "source_key": "curated_draft",
            "description": "Phase 1 OSRM reachability evidence for the original 15 draft candidate hospitals (45 routes); preserved Phase 1 evidence.",
            "hospitals": 15,
        },
    ]
    derived_artifacts: list[dict[str, Any]] = []
    for spec in derived_specs:
        path = ROOT / spec["path"]
        if not path.exists():
            raise SystemExit(f"missing derived artifact {spec['path']}")
        entry = dict(spec)
        entry["sha256"] = sha256(path)
        entry["bytes"] = path.stat().st_size
        derived_artifacts.append(entry)
    manifest["derived_artifacts"] = derived_artifacts

    curated_artifacts = []
    for rel, desc in [
        ("data/curated/corridor.geojson", "Curated draft OSRM-calibrated corridor geometry (corridor-x; 1,325 points; not official NHAI alignment; no official black-spot data)."),
        ("data/curated/hospitals.csv", "Curated draft hospital entities H001-H120 (15 Phase 1 TAEI + 105 new NK48-only); coords_checked=0, phone_verified=0; is_emergency not asserted for NK48-only rows."),
        ("data/curated/designations.csv", "Curated draft designations: 15 TAEI + 120 NK48 (separate schemes/levels, not merged); effective_on blank where not stated."),
    ]:
        path = ROOT / rel
        curated_artifacts.append(
            {
                "path": rel,
                "description": desc,
                "sha256": sha256(path),
                "bytes": path.stat().st_size,
            }
        )
    manifest["curated_artifacts"] = curated_artifacts

    MANIFEST.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(
        f"manifest updated: documents={len(documents)} curated_sources={len(manifest['curated_sources'])} "
        f"derived_artifacts={len(derived_artifacts)} curated_artifacts={len(curated_artifacts)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
