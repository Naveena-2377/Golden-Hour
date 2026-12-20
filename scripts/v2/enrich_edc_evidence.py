"""Hospital capability evidence from CMCHIS EDC annexures (OCR snapshots), with strict checks.

Local only. Inputs: data/statewide/raw/downloads-2026-12-20/evidence/ocr/ (written by
scripts/v2/ocr_evidence_pdfs.py), the TPA register and the enriched directory.

Every row must pass all of these checks, otherwise it is refused and counted:
  - the source is a registered EDC snapshot with an OCR file and a sha256;
  - the capability code is in config/v2/capabilities.yaml;
  - the value is documented_in_source (positive) or documented_limitation (an explicit
    "not available" statement). Absence is never written: unknown and not-stated produce no row;
  - the quote is at most 300 characters and occurs verbatim (whitespace and case normalised) on the
    stated page of the saved OCR text;
  - identity is high: the printed name equals exactly one TPA record name, that record's entity code is
    unique, the directory row carrying that entity code is unique, and the printed district matches.
    Anything else goes to the identity hold list and produces no capability rows.

Writes (after the overlay has been rebuilt by load_enrichment_overlay.py --release-db):
  data/statewide/enriched/Capability_Evidence_EDC.csv   full row detail (quote, page, identity basis)
  data/statewide/enriched/EDC_Identity_Hold.csv         identity holds, no capability rows
  data/statewide/enriched/overlay.sqlite                capability_evidence (attach path),
                                                        capability_evidence_edc, identity_review,
                                                        source_registry

Run order:
  .venv/Scripts/python.exe -I scripts/v2/enrich_hospitals.py
  .venv/Scripts/python.exe -I scripts/v2/load_enrichment_overlay.py --release-db <release.db>
  .venv/Scripts/python.exe -I scripts/v2/enrich_edc_evidence.py
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from enrich_sources_web import load_capabilities  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "data" / "statewide" / "raw" / "downloads-2026-12-20" / "evidence"
OCR_DIR = EVIDENCE / "ocr"
ENRICHED = ROOT / "data" / "statewide" / "enriched"
DIRECTORY = ENRICHED / "Tamil_Nadu_Trauma_Care_Hospitals_Enriched.csv"
TPA_CSV = ROOT / "data" / "statewide" / "raw" / "tpa-hospitals-2026-12-19.csv"
CAP_YAML = ROOT / "config" / "v2" / "capabilities.yaml"
OVERLAY = ENRICHED / "overlay.sqlite"
EVIDENCE_OUT = ENRICHED / "Capability_Evidence_EDC.csv"
HOLD_OUT = ENRICHED / "EDC_Identity_Hold.csv"
STATS_OUT = ENRICHED / "EDC_Evidence_Stats.json"

POSITIVE = "documented_in_source"
LIMITATION = "documented_limitation"
MAX_QUOTE = 300
RETRIEVED = "2026-12-20"
LICENCE = "permission_required_unresolved"

# Source registry. page text comes from the OCR file, which has "=== PAGE n ===" markers.
SOURCES = {
    "96th": {
        "source_id": "CMCHIS_EDC_96TH_2026_04_08",
        "pdf": "96th_EDC.pdf",
        "ocr": "96th_EDC.ocr.txt",
        "meeting_date": "2026-04-08",
    },
    "93rd": {
        "source_id": "CMCHIS_EDC_93RD_2026_01_02",
        "pdf": "93rd_EDC_minutes.pdf",
        "ocr": "93rd_EDC_minutes.ocr.txt",
        "meeting_date": "2026-01-02",
    },
    "90th": {
        "source_id": "CMCHIS_EDC_90TH_2025_09_24",
        "pdf": "90th_EDC_Meeting.pdf",
        "ocr": "90th_EDC_Meeting.ocr.txt",
        "meeting_date": "2025-09-24",
    },
}

# District spellings used in the EDC annexures that differ from the directory spelling.
DISTRICT_ALIASES = {"chengalpet": "chengalpattu", "thiruvallur": "tiruvallur", "thiruvannamalai": "tiruvannamalai",
                    "tirupur": "tiruppur", "thiruvanamalai": "tiruvannamalai"}

# Mentions taken from the annexures. Each one was checked against the page image.
# (mention key, source key, annexure, page, printed name, printed district, level)
MENTIONS = [
    ("90th-L2", "90th", "Annexure L", 16, "Amudham Hospital, Tiruvannamalai, TN.", "Tiruvannamalai", "Level 2"),
    ("90th-L3", "90th", "Annexure L", 16, "Be Well Hospital, Anna Nagar, Thiruvallur TN.", "Thiruvallur", "level-3"),
    ("90th-L1", "90th", "Annexure L", 16, "Anand Hospital, Tiruvallur TN.", "Tiruvallur", "level-3"),
    ("90th-L4", "90th", "Annexure L", 17, "Balaji Multispecialty Hospital, Madurai, TN.", "Madurai", "level-3"),
    ("90th-L5", "90th", "Annexure L", 17, "Kauvery Hospital, Hosur,Krishnagiri TN.", "Krishnagiri", "Level 2"),
    ("96th-F1", "96th", "Annexure F", 8, "OMS Hospital", "Tiruppur", "LEVEL 3"),
    ("96th-F2", "96th", "Annexure F", 8, "Matheswari Medical Center and Hospital, Tiruppur, TN", "Tiruppur", "LEVEL 3"),
    ("96th-F3", "96th", "Annexure F", 8, "Naam Hospital, Salem, TN.", "Salem", "LEVEL 3"),
    ("96th-F4", "96th", "Annexure F", 8, "Shri Sathya Sai Medical College, Chengalpet TN.", "Chengalpet", "LEVEL 1"),
    ("93rd-H1", "93rd", "Annexure H", 19, "RANGA SPR SPL HOSP AND NEUROCARE, DHARMAPURI, TN.", "Thiruvannamalai", "LEVEL 3"),
    ("93rd-H2", "93rd", "Annexure H", 19, "MK MULTISPECIALTY HOSPITAL, KRISHNAGIRI, TN.", "Krishnagiri", "LEVEL 3"),
    ("93rd-H3", "93rd", "Annexure H", 19, "KANYAKUMARI MED MISSN RESRCH CENT, KANYAKUMARI TN.", "Kanyakumari", "LEVEL 1"),
    ("93rd-H4", "93rd", "Annexure H", 19, "SALEM POLYCLINIC (K.N.RAO MEMORIAL HOSPITAL)", "Salem", "LEVEL 2"),
]

# Capability rows. (mention key, capability code, kind, quote, note). kind: "pos" or "lim".
# Quotes are copied from the OCR text and verified by the script against the stated page.
ROWS = [
    # 90th Annexure L, row 2: Amudham Hospital (Level 2)
    ("90th-L2", "icu", "pos", "Icu with ventilators available", "ICU with ventilators listed in the annexure row"),
    ("90th-L2", "ventilator", "pos", "Icu with ventilators available", "ventilators listed in the annexure row"),
    ("90th-L2", "operating_theatre", "pos", "operation theatre with laminar air, hepa filter& c- arm", ""),
    ("90th-L2", "emergency_department", "pos", "casualty with basic infrastructure available", "casualty listed as basic infrastructure"),
    ("90th-L2", "blood_storage", "pos", "blood storage available (which is mandatory", ""),
    ("90th-L2", "xray", "pos", "Portable x ray and usg available", "portable X-ray"),
    ("90th-L2", "ultrasound", "pos", "Portable x ray and usg available", "USG"),
    ("90th-L2", "ct", "pos", "Ct and MRI available(which is mandatory for", ""),
    ("90th-L2", "mri", "pos", "Ct and MRI available(which is mandatory for", ""),
    ("90th-L2", "general_medicine", "pos", "General medicine, anaesthetist, orthopaedician, Neurosurgeon", "in-house or on-call status not stated"),
    ("90th-L2", "anaesthesia", "pos", "anaesthetist, orthopaedician, Neurosurgeon", "in-house or on-call status not stated"),
    ("90th-L2", "orthopaedics", "pos", "anaesthetist, orthopaedician, Neurosurgeon", "in-house or on-call status not stated"),
    ("90th-L2", "neurosurgery", "pos", "anaesthetist, orthopaedician, Neurosurgeon", "in-house or on-call status not stated"),
    ("90th-L2", "vascular_surgeries", "pos", "and Vascular surgeon  available", "in-house or on-call status not stated"),
    # 90th Annexure L, row 3: Be Well Hospital, Anna Nagar (Level 3)
    ("90th-L3", "icu", "pos", "Icu with ventilators available, operation", ""),
    ("90th-L3", "ventilator", "pos", "Icu with ventilators available, operation", ""),
    ("90th-L3", "operating_theatre", "pos", "operation theatre with laminar air, hepa filter& c- arm", ""),
    ("90th-L3", "emergency_department", "pos", "casualty with basic infrastructure available", ""),
    ("90th-L3", "blood_storage", "lim", "blood storage not available (which is mandatory", "source says blood storage not available"),
    ("90th-L3", "xray", "pos", "Portable x ray and usg available", ""),
    ("90th-L3", "ultrasound", "pos", "Portable x ray and usg available", ""),
    ("90th-L3", "ct", "pos", "Ct available and mri not available(which is", ""),
    ("90th-L3", "mri", "lim", "Ct available and mri not available(which is", "source says MRI not available"),
    ("90th-L3", "general_medicine", "pos", "General medicine, anaesthetist, orthopaedician,", "in-house or on-call status not stated"),
    ("90th-L3", "anaesthesia", "pos", "General medicine, anaesthetist, orthopaedician,", "in-house or on-call status not stated"),
    ("90th-L3", "orthopaedics", "pos", "General medicine, anaesthetist, orthopaedician,", "in-house or on-call status not stated"),
    ("90th-L3", "neurosurgery", "pos", "Neurosurgeon and Vascular surgeon", "in-house or on-call status not stated"),
    ("90th-L3", "vascular_surgeries", "pos", "Neurosurgeon and Vascular surgeon", "in-house or on-call status not stated"),
    # 90th Annexure L, row 5: Kauvery Hospital, Hosur (Level 2)
    ("90th-L5", "icu", "pos", "blood storage icu with ventilators available", ""),
    ("90th-L5", "ventilator", "pos", "blood storage icu with ventilators available", ""),
    ("90th-L5", "operating_theatre", "pos", "operation theatre with laminar air, hepa filter& c- arm", ""),
    ("90th-L5", "emergency_department", "pos", "casualty with basic infrastructure available", ""),
    ("90th-L5", "blood_storage", "pos", "blood storage available (which is mandatory", ""),
    ("90th-L5", "xray", "pos", "Portable x ray and usg available", ""),
    ("90th-L5", "ultrasound", "pos", "Portable x ray and usg available", ""),
    ("90th-L5", "ct", "pos", "Ct and MRI available(which is mandatory for", ""),
    ("90th-L5", "mri", "pos", "Ct and MRI available(which is mandatory for", ""),
    ("90th-L5", "general_medicine", "pos", "General medicine, anaesthetist, orthopaedician, Neurosurgeon", "in-house or on-call status not stated"),
    ("90th-L5", "anaesthesia", "pos", "anaesthetist, orthopaedician, Neurosurgeon", "in-house or on-call status not stated"),
    ("90th-L5", "orthopaedics", "pos", "anaesthetist, orthopaedician, Neurosurgeon", "in-house or on-call status not stated"),
    ("90th-L5", "neurosurgery", "pos", "anaesthetist, orthopaedician, Neurosurgeon", "in-house or on-call status not stated"),
    ("90th-L5", "vascular_surgeries", "pos", "and Vascular surgeon  available", "in-house or on-call status not stated"),
    # 90th Annexure L, row 1: Anand Hospital, Tiruvallur (Level 3). Identity resolved (NK48-747).
    ("90th-L1", "icu", "pos", "Icu with ventilators available, operation", ""),
    ("90th-L1", "ventilator", "pos", "Icu with ventilators available, operation", ""),
    ("90th-L1", "operating_theatre", "pos", "operation theatre with laminar air, hepa filter& c- arm", ""),
    ("90th-L1", "emergency_department", "pos", "casualty with basic infrastructure available", ""),
    ("90th-L1", "blood_storage", "lim", "blood storage not available (which is mandatory", "source says blood storage not available"),
    ("90th-L1", "xray", "pos", "Portable x ray and usg available", ""),
    ("90th-L1", "ultrasound", "pos", "Portable x ray and usg available", ""),
    ("90th-L1", "ct", "pos", "Ct available and mri not available(which is", ""),
    ("90th-L1", "mri", "lim", "Ct available and mri not available(which is", "source says MRI not available"),
    ("90th-L1", "general_medicine", "pos", "General medicine, anaesthetist,orthopaedician,", "in-house or on-call status not stated"),
    ("90th-L1", "anaesthesia", "pos", "anaesthetist,orthopaedician,", "in-house or on-call status not stated"),
    ("90th-L1", "orthopaedics", "pos", "anaesthetist,orthopaedician,", "in-house or on-call status not stated"),
    ("90th-L1", "neurosurgery", "pos", "Neurosurgeon and Vascular surgeon", "in-house or on-call status not stated"),
    ("90th-L1", "vascular_surgeries", "pos", "Neurosurgeon and Vascular surgeon", "in-house or on-call status not stated"),
    # 90th Annexure L, row 4: Balaji Multispecialty Hospital, Madurai (Level 3). Identity resolved (NK48-699).
    ("90th-L4", "icu", "pos", "Icu with ventilators available, operation", ""),
    ("90th-L4", "ventilator", "pos", "Icu with ventilators available, operation", ""),
    ("90th-L4", "operating_theatre", "pos", "operation theatre with laminar air, hepa filter& c- arm", ""),
    ("90th-L4", "emergency_department", "pos", "casualty with basic infrastructure", ""),
    ("90th-L4", "blood_storage", "lim", "blood storage not available (which is mandatory", "source says blood storage not available"),
    ("90th-L4", "xray", "pos", "Portable x ray and usg available", ""),
    ("90th-L4", "ultrasound", "pos", "Portable x ray and usg available", ""),
    ("90th-L4", "ct", "lim", "Ct and mri not available(which is mandatory", "source says CT not available"),
    ("90th-L4", "mri", "lim", "Ct and mri not available(which is mandatory", "source says MRI not available"),
    ("90th-L4", "general_medicine", "pos", "General medicine,", "in-house or on-call status not stated"),
    ("90th-L4", "general_surgery", "pos", "general surgery, anaesthetist and", "in-house or on-call status not stated"),
    ("90th-L4", "anaesthesia", "pos", "general surgery, anaesthetist and", "in-house or on-call status not stated"),
    # 96th Annexure F, row 3: Naam Hospital, Salem (Level 3)
    ("96th-F3", "icu", "pos", "Basic infrastructure with ICU with 12", "ICU with 12 ventilators"),
    ("96th-F3", "ventilator", "pos", "Basic infrastructure with ICU with 12", "ICU with 12 ventilators"),
    ("96th-F3", "operating_theatre", "pos", "Operation Theatre, Casualty, In", ""),
    ("96th-F3", "emergency_department", "pos", "Casualty, In house Laboratory , Blood Storage (Tieup)", ""),
    ("96th-F3", "blood_storage", "pos", "Blood Storage (Tieup)", "source words: tie-up arrangement"),
    ("96th-F3", "ultrasound", "pos", "USG, ECHO, CT facilties available", ""),
    ("96th-F3", "ct", "pos", "USG, ECHO, CT facilties available", ""),
    ("96th-F3", "mri", "lim", "MRI Scan not available(Mandatory for Level 1", "source says MRI not available"),
    ("96th-F3", "neurosurgery", "pos", "Neurosurgeon, Plastic Surgeon,", "on call (source: available as oncall consultants)"),
    ("96th-F3", "plastic_surgery", "pos", "Neurosurgeon, Plastic Surgeon,", "on call (source: available as oncall consultants)"),
    ("96th-F3", "vascular_surgeries", "pos", "Vascular Surgeon, available as oncall", "on call"),
    ("96th-F3", "cardiothoracic_surgeries", "lim", "Cardiothoracic Surgeon not available, General Surgeon", "source says cardiothoracic surgeon not available"),
    ("96th-F3", "general_surgery", "pos", "General Surgeon, General Medicine, Orthopedician, Anaesthetist are available as In house consultant", "in house consultant"),
    ("96th-F3", "general_medicine", "pos", "General Surgeon, General Medicine, Orthopedician, Anaesthetist are available as In house consultant", "in house consultant"),
    ("96th-F3", "orthopaedics", "pos", "General Surgeon, General Medicine, Orthopedician, Anaesthetist are available as In house consultant", "in house consultant"),
    ("96th-F3", "anaesthesia", "pos", "General Surgeon, General Medicine, Orthopedician, Anaesthetist are available as In house consultant", "in house consultant"),
    # 96th Annexure F, row 4: Shri Sathya Sai Medical College, Chengalpet (Level 1)
    ("96th-F4", "icu", "pos", "Icu With Ventilators Available", ""),
    ("96th-F4", "ventilator", "pos", "Icu With Ventilators Available", ""),
    ("96th-F4", "operating_theatre", "pos", "Theater With Laminar Air, Hepa Filter& C-", ""),
    ("96th-F4", "emergency_department", "pos", "Casualty With Basic Infrastructure", ""),
    ("96th-F4", "blood_storage", "pos", "Blood Storage  Available", ""),
    ("96th-F4", "xray", "pos", "X Ray And Usg Available", ""),
    ("96th-F4", "ultrasound", "pos", "X Ray And Usg Available", ""),
    ("96th-F4", "ct", "pos", "Ct available And", ""),
    ("96th-F4", "mri", "pos", "Mri Available. Inhouse neurosurgeon, plastic", ""),
    ("96th-F4", "neurosurgery", "pos", "Inhouse neurosurgeon, plastic", "in-house"),
    ("96th-F4", "plastic_surgery", "pos", "Inhouse neurosurgeon, plastic", "in-house"),
    ("96th-F4", "vascular_surgeries", "pos", "surgeon, vascular surgeon and cardiothoracic", "in-house"),
    ("96th-F4", "cardiothoracic_surgeries", "pos", "surgeon, vascular surgeon and cardiothoracic", "in-house"),
    ("96th-F4", "general_medicine", "pos", "Anaesthetist And Orthopaedician Available", "in-house or on-call status not stated"),
    ("96th-F4", "anaesthesia", "pos", "Anaesthetist And Orthopaedician Available", "in-house or on-call status not stated"),
    ("96th-F4", "orthopaedics", "pos", "Anaesthetist And Orthopaedician Available", "in-house or on-call status not stated"),
    # 93rd Annexure H, row 2: MK Multispecialty Hospital, Krishnagiri (Level 3)
    ("93rd-H2", "icu", "pos", "ICU with ventilators, casualty ,blood storage,", ""),
    ("93rd-H2", "ventilator", "pos", "ICU with ventilators, casualty ,blood storage,", ""),
    ("93rd-H2", "emergency_department", "pos", "casualty ,blood storage", ""),
    ("93rd-H2", "blood_storage", "pos", "casualty ,blood storage", ""),
    ("93rd-H2", "xray", "pos", "portable x ray , USG, CT,and echo available", ""),
    ("93rd-H2", "ultrasound", "pos", "portable x ray , USG, CT,and echo available", ""),
    ("93rd-H2", "ct", "pos", "portable x ray , USG, CT,and echo available", ""),
    # 93rd Annexure H, row 3: Kanyakumari Med Missn Resrch Cent (Level 1)
    ("93rd-H3", "icu", "pos", "ICU with ventilators, casualty ,blood storage,", ""),
    ("93rd-H3", "ventilator", "pos", "ICU with ventilators, casualty ,blood storage,", ""),
    ("93rd-H3", "emergency_department", "pos", "casualty ,blood storage", ""),
    ("93rd-H3", "blood_storage", "pos", "casualty ,blood storage", ""),
    ("93rd-H3", "xray", "pos", "portable x ray , USG, CT,and echo", ""),
    ("93rd-H3", "ultrasound", "pos", "portable x ray , USG, CT,and echo", ""),
    ("93rd-H3", "ct", "pos", "portable x ray , USG, CT,and echo", ""),
]

# Identity holds are reported with a reason. Mentions that are not resolved produce no rows.
HOLD_COLUMNS = ["mention", "source_id", "page", "printed_name", "printed_district", "reason", "candidates"]
EVIDENCE_COLUMNS = [
    "hospital_id", "release_name", "capability_code", "value", "status", "source_id", "source_url",
    "source_period", "page", "quote", "identity_basis", "identity_confidence", "retrieved_on", "note",
]
EDC_DECISION = "matched_unambiguous"
HOLD_DECISION = "edc_identity_hold"
SOURCE_URL = {
    "96th": "https://chtn.cmchistn.com/media/documents/2026/04/96th_EDC.pdf",
    "93rd": "https://chtn.cmchistn.com/media/documents/2026/03/93rd_EDC_minutes.pdf",
    "90th": "https://docs.cmchistn.com/edc/90th_EDC_Meeting.pdf",
}


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def norm_name(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()


def norm_district(text: str) -> str:
    d = norm_name(text)
    return DISTRICT_ALIASES.get(d, d)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def page_texts(ocr_path: Path) -> dict[int, str]:
    """Split an OCR file with '=== PAGE n ===' markers into {page: text}."""
    out: dict[int, str] = {}
    current = None
    buf: list[str] = []
    for line in ocr_path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^=== PAGE (\d+) ===$", line)
        if m:
            if current is not None:
                out[current] = "\n".join(buf)
            current = int(m.group(1))
            buf = []
        elif current is not None:
            buf.append(line)
    if current is not None:
        out[current] = "\n".join(buf)
    return out


def quote_on_page(quote: str, page_text: str) -> bool:
    if not quote or len(quote) > MAX_QUOTE:
        return False
    return norm(quote) in norm(page_text)


def _rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def resolve_identity(name: str, district: str, tpa: list[dict], directory: list[dict]) -> tuple[dict | None, str, list[str]]:
    """High identity only: exact name in TPA (unique), unique entity code in directory, district consistent."""
    key = norm_name(name)
    recs = [r for r in tpa if norm_name(r["hospital_name"]) == key]
    if not recs:
        return None, "no_exact_name_in_tpa_register", []
    if len(recs) > 1:
        return None, "name_not_unique_in_tpa_register", [r["entity_code"] for r in recs]
    code = recs[0]["entity_code"]
    matches = [h for h in directory if h.get("cmchis_entity_code", "").strip() == code]
    if not matches:
        return None, "entity_code_not_in_directory", [code]
    if len(matches) > 1:
        return None, "entity_code_not_unique_in_directory", [m["hospital_id"] for m in matches]
    hosp = matches[0]
    if hosp.get("identity_review_required", "").strip().lower() == "true":
        return None, "directory_identity_review_required", [hosp["hospital_id"]]
    if norm_district(district) != norm_district(hosp["district"]):
        return None, "district_mismatch", [hosp["hospital_id"]]
    return hosp, "entity_code_and_exact_name_and_district", [hosp["hospital_id"]]


def build(write_outputs: bool = True) -> dict:
    vocab = load_capabilities(CAP_YAML)
    directory = _rows(DIRECTORY)
    tpa = _rows(TPA_CSV)
    pages = {k: page_texts(OCR_DIR / s["ocr"]) for k, s in SOURCES.items()}
    registry = {}
    for k, s in SOURCES.items():
        registry[s["source_id"]] = {
            "source_id": s["source_id"],
            "file": s["pdf"],
            "sha256": sha256(EVIDENCE / s["pdf"]),
            "bytes": (EVIDENCE / s["pdf"]).stat().st_size,
            "licence_status": LICENCE,
            "use_in_this_run": "edc_annexure_hospital_capability_evidence",
            "ocr_file": s["ocr"],
            "ocr_sha256": sha256(OCR_DIR / s["ocr"]),
            "ocr_method": "tesseract_eng_tam_psm6_300dpi; annexure pages visually checked",
        }

    mention_hosp: dict[str, dict] = {}
    holds: list[dict] = []
    identity_rows: list[dict] = []
    for key, src_key, annex, page, name, district, level in MENTIONS:
        s = SOURCES[src_key]
        hosp, reason, cands = resolve_identity(name, district, tpa, directory)
        if hosp is None:
            holds.append({"mention": key, "source_id": s["source_id"], "page": f"{annex} p.{page}",
                          "printed_name": name, "printed_district": district, "reason": reason,
                          "candidates": ";".join(cands)})
            identity_rows.append({"source_id": s["source_id"], "source_row": key, "source_name": name,
                                  "decision": HOLD_DECISION, "candidate_hospital_id": "",
                                  "candidate_ids_considered": ";".join(cands), "top_score": "",
                                  "merge_performed": "no"})
        else:
            mention_hosp[key] = hosp
            identity_rows.append({"source_id": s["source_id"], "source_row": key, "source_name": name,
                                  "decision": EDC_DECISION, "candidate_hospital_id": hosp["hospital_id"],
                                  "candidate_ids_considered": hosp["hospital_id"], "top_score": "1.0",
                                  "merge_performed": "no"})

    mention_meta = {m[0]: m for m in MENTIONS}
    counters: Counter = Counter()
    evidence: list[dict] = []
    for key, code, kind, quote, note in ROWS:
        if key not in mention_meta:
            counters["unknown_mention"] += 1
            continue
        _, src_key, annex, page, name, district, level = mention_meta[key]
        s = SOURCES[src_key]
        if code not in vocab:
            counters["capability_not_in_vocabulary_refused"] += 1
            continue
        if kind not in ("pos", "lim"):
            counters["bad_kind"] += 1
            continue
        if key not in mention_hosp:
            counters["identity_hold_no_rows"] += 1
            continue
        if not quote_on_page(quote, pages[src_key].get(page, "")):
            counters["quote_not_on_stated_ocr_page_refused"] += 1
            continue
        hosp = mention_hosp[key]
        evidence.append({
            "hospital_id": hosp["hospital_id"],
            "release_name": name,
            "capability_code": code,
            "value": POSITIVE if kind == "pos" else LIMITATION,
            "status": POSITIVE if kind == "pos" else LIMITATION,
            "source_id": s["source_id"],
            "source_url": SOURCE_URL[src_key],
            "source_period": s["meeting_date"],
            "page": f"{annex} p.{page} (OCR p.{page})",
            "quote": quote,
            "identity_basis": "entity_code_and_exact_name_and_district",
            "identity_confidence": "high",
            "retrieved_on": RETRIEVED,
            "note": note,
        })
        counters["rows_" + kind] += 1

    evidence.sort(key=lambda r: (r["hospital_id"], r["capability_code"], r["source_id"]))
    by_hosp: dict[str, list[dict]] = {}
    for r in evidence:
        by_hosp.setdefault(r["hospital_id"], []).append(r)
    summary = {
        "sources": {sid: {k: v for k, v in r.items()} for sid, r in registry.items()},
        "mentions_total": len(MENTIONS),
        "mentions_identity_resolved": len(mention_hosp),
        "identity_holds": len(holds),
        "identity_hold_reasons": dict(Counter(h["reason"] for h in holds)),
        "rows_total": len(evidence),
        "rows_positive": sum(1 for r in evidence if r["status"] == POSITIVE),
        "rows_limitation": sum(1 for r in evidence if r["status"] == LIMITATION),
        "rows_by_source": dict(Counter(r["source_id"] for r in evidence)),
        "rows_refused": {k: v for k, v in counters.items() if not k.startswith("rows_")},
        "hospitals_with_documented_rows": len(by_hosp),
        "hospitals_with_icu": sorted({r["hospital_id"] for r in evidence if r["capability_code"] in ("icu", "ventilator") and r["status"] == POSITIVE}),
        "hospitals_with_emergency_or_trauma": sorted({r["hospital_id"] for r in evidence if r["capability_code"] in ("emergency_department", "trauma_care", "emergency_medicine") and r["status"] == POSITIVE}),
        "hospitals_with_specialists": sorted({r["hospital_id"] for r in evidence if r["capability_code"] in ("neurosurgery", "vascular_surgeries", "plastic_surgery", "cardiothoracic_surgeries", "general_medicine", "anaesthesia", "orthopaedics", "general_surgery") and r["status"] == POSITIVE}),
        "hospitals_with_documented_limitations": sorted({r["hospital_id"] for r in evidence if r["status"] == LIMITATION}),
        "rows_capability_codes": dict(Counter(r["capability_code"] for r in evidence)),
    }
    if write_outputs:
        ENRICHED.mkdir(parents=True, exist_ok=True)
        with EVIDENCE_OUT.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=EVIDENCE_COLUMNS, extrasaction="ignore", lineterminator="\n")
            w.writeheader()
            w.writerows(evidence)
        with HOLD_OUT.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=HOLD_COLUMNS, lineterminator="\n")
            w.writeheader()
            w.writerows(holds)
        STATS_OUT.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if OVERLAY.exists():
            write_overlay(OVERLAY, evidence, identity_rows, registry)
    summary["_evidence"] = evidence
    return summary


def write_overlay(db: Path, evidence: list[dict], identity_rows: list[dict], registry: dict) -> None:
    con = sqlite3.connect(db)
    try:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS capability_evidence_edc (
                evidence_seq INTEGER PRIMARY KEY,
                hospital_id TEXT NOT NULL,
                capability_code TEXT NOT NULL,
                value TEXT NOT NULL,
                status TEXT NOT NULL,
                source_id TEXT NOT NULL,
                source_url TEXT NOT NULL,
                source_period TEXT NOT NULL,
                page TEXT NOT NULL,
                quote TEXT NOT NULL,
                identity_basis TEXT NOT NULL,
                identity_confidence TEXT NOT NULL,
                retrieved_on TEXT NOT NULL,
                note TEXT NOT NULL
            );
            """
        )
        con.execute("DELETE FROM capability_evidence_edc")
        con.execute("DELETE FROM capability_evidence WHERE source_id LIKE 'CMCHIS_EDC_%'")
        con.execute("DELETE FROM identity_review WHERE source_id LIKE 'CMCHIS_EDC_%'")
        con.executemany(
            "INSERT INTO capability_evidence_edc (hospital_id, capability_code, value, status, source_id, source_url, "
            "source_period, page, quote, identity_basis, identity_confidence, retrieved_on, note) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [tuple(r[c] for c in ("hospital_id", "capability_code", "value", "status", "source_id", "source_url",
                                  "source_period", "page", "quote", "identity_basis", "identity_confidence",
                                  "retrieved_on", "note")) for r in evidence],
        )
        # Attach path: the loader reads capability_evidence. The quote travels in note.
        con.executemany(
            "INSERT INTO capability_evidence (hospital_id, field, value, status, source_id, source_period, page, note) "
            "VALUES (?,?,?,?,?,?,?,?)",
            [(r["hospital_id"], r["capability_code"], r["value"], r["status"], r["source_id"], r["source_period"],
              r["page"], f"quote: {r['quote']} | {r['note']}") for r in evidence],
        )
        con.executemany(
            "INSERT INTO identity_review (source_id, source_row, source_name, decision, candidate_hospital_id, "
            "candidate_ids_considered, top_score, merge_performed) VALUES (?,?,?,?,?,?,?,?)",
            [tuple(r[c] for c in ("source_id", "source_row", "source_name", "decision", "candidate_hospital_id",
                                  "candidate_ids_considered", "top_score", "merge_performed")) for r in identity_rows],
        )
        con.executemany(
            "INSERT OR REPLACE INTO source_registry (source_id, file, sha256, bytes, licence_status, use_in_this_run) "
            "VALUES (?,?,?,?,?,?)",
            [(r["source_id"], r["file"], r["sha256"], r["bytes"], r["licence_status"], r["use_in_this_run"])
             for r in registry.values()],
        )
        con.commit()
    finally:
        con.close()


def main() -> int:
    summary = build()
    summary.pop("_evidence", None)
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
