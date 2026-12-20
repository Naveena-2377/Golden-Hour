"""Extract insurer disclosure PDFs to per-page text and build local insurer evidence rows.

Reproducible pipeline (local only; every output is under git-ignored data/statewide/):
  1. Per-page text extraction (pypdf, PyMuPDF fallback for empty pages) saved to
     data/statewide/raw/bulk/insurer_text/<stem>.txt with '=== PAGE n ===' markers, plus
     text_layer_status.json.
  2. Hospital identity: a saved-text line is a candidate only if it contains a normalised hospital
     name from the release (v2_hospital, state Tamil Nadu) or the 779-row trauma directory AND the
     normalised district of that hospital. Identity is accepted only when the (name, district) pair
     maps to exactly one release hospital. Everything else goes to the review list.
  3. Field extraction on accepted lines: numeric counts -> insurer_numeric_fields.csv; capability
     codes (checked against config/v2/capabilities.yaml) and address -> insurer_evidence.csv.
     Unmapped fields (for example accreditation without a vocabulary code) are reported, not written.
  4. Every quote is verified as an exact substring of the saved page text before a row is written.
     Rows without a verified quote are refused.

Usage: .venv/Scripts/python.exe scripts/v2/extract_insurer_evidence.py
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
import sys
import unicodedata
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
BULK = ROOT / "data" / "statewide" / "raw" / "bulk"
DISCLOSURE_DIR = BULK / "insurer_disclosures"
TEXT_DIR = BULK / "insurer_text"
ENRICHED = ROOT / "data" / "statewide" / "enriched"
EVIDENCE_CSV = ENRICHED / "insurer_evidence.csv"
NUMERIC_CSV = ENRICHED / "insurer_numeric_fields.csv"
REVIEW_CSV = ENRICHED / "insurer_identity_review.csv"
SUMMARY_JSON = ENRICHED / "insurer_extraction_summary.json"
TRAUMA_CSV = ENRICHED / "Tamil_Nadu_Trauma_Care_Hospitals_Enriched.csv"
RELEASE_DB = ROOT / "data" / "out" / "golden-v2.db"
CAPABILITIES_YAML = ROOT / "config" / "v2" / "capabilities.yaml"

LICENCE_STATUS = "permission_required_unresolved"
MAX_QUOTE = 300

EVIDENCE_FIELDS = [
    "evidence_id", "release_hospital_id", "source_id", "source_locator", "capability_code",
    "field", "value", "quote", "source_date", "licence_status", "identity_confidence",
]
NUMERIC_FIELDS = [
    "evidence_id", "release_hospital_id", "source_id", "source_locator", "numeric_field",
    "value", "quote", "source_date", "licence_status", "identity_confidence",
]
REVIEW_FIELDS = ["source_id", "source_locator", "quote", "candidate_names", "reason"]

SOURCES = [
    {"source_id": "insurer_new_india_pd_march_2025", "file": "new_india_public_disclosure_march_2025.pdf", "date": "2025-03"},
    {"source_id": "insurer_new_india_pd_march_2024", "file": "new_india_public_disclosure_march_2024.pdf", "date": "2024-03"},
    {"source_id": "insurer_paramount_tpa_nia_fy2324", "file": "paramount_nia_fy23_24.pdf", "date": "2024-03"},
    {"source_id": "insurer_sbi_general_policy_doc_a", "file": "sbi_general_doc_a.pdf", "date": ""},
    {"source_id": "insurer_sbi_general_policy_doc_b", "file": "sbi_general_doc_b.pdf", "date": ""},
]

# Numeric hospital-level fields (never capability rows).
NUMERIC_PATTERNS = {
    "total_beds": re.compile(r"\b(?:total\s+(?:number\s+of\s+)?(?:in-?patient\s+)?beds|bed\s+strength)\b[^\d\n]{0,40}(\d[\d,]*)", re.IGNORECASE),
    "icu_beds_total": re.compile(r"\b(?:icu|intensive\s+care)\s+beds?\b[^\d\n]{0,40}(\d[\d,]*)", re.IGNORECASE),
    "doctors_count": re.compile(r"\b(?:number\s+of\s+(?:qualified\s+)?doctors|doctors?\s+on\s+(?:rolls|staff))\b[^\d\n]{0,40}(\d[\d,]*)", re.IGNORECASE),
}
# Presence phrases mapped to vocabulary codes in config/v2/capabilities.yaml.
CAPABILITY_PATTERNS = {
    "icu": re.compile(r"\bICU\b|intensive\s+care\s+unit", re.IGNORECASE),
    "critical_care": re.compile(r"\bcritical\s+care\b", re.IGNORECASE),
    "trauma_care": re.compile(r"\btrauma\s+care\b", re.IGNORECASE),
    "emergency_department": re.compile(r"\bemergency\s+(?:department|ward|services?)\b", re.IGNORECASE),
    "cardiology": re.compile(r"\bcardiology\b", re.IGNORECASE),
    "neurology": re.compile(r"\bneurology\b", re.IGNORECASE),
    "neurosurgery": re.compile(r"\bneurosurg", re.IGNORECASE),
    "orthopaedics": re.compile(r"\borth(?:o)?paed", re.IGNORECASE),
    "nephrology": re.compile(r"\bnephrolog", re.IGNORECASE),
    "neonatology": re.compile(r"\bneonatolog", re.IGNORECASE),
    "paediatrics": re.compile(r"\bpaediatric|\bpediatric", re.IGNORECASE),
    "anaesthesia": re.compile(r"\banaesthe|\banesthe", re.IGNORECASE),
    "general_surgery": re.compile(r"\bgeneral\s+surgery\b", re.IGNORECASE),
}
ADDRESS_PATTERN = re.compile(r"\baddress\s*[:\-]\s*(.{5,200})", re.IGNORECASE)


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def _has_token_phrase(text_norm: str, phrase_norm: str) -> bool:
    return bool(phrase_norm) and re.search(r"(?<![a-z0-9])" + re.escape(phrase_norm) + r"(?![a-z0-9])", text_norm) is not None


def load_vocab() -> set[str]:
    data = yaml.safe_load(CAPABILITIES_YAML.read_text(encoding="utf-8"))
    return {c["code"] for c in data["capabilities"]}


# ---------------------------------------------------------------- step 1: text
def extract_pages(pdf_path: Path) -> tuple[list[str], str]:
    import pypdf

    reader = pypdf.PdfReader(str(pdf_path))
    pages = [(p.extract_text() or "") for p in reader.pages]
    engine = "pypdf"
    empty = [i for i, t in enumerate(pages) if not t.strip()]
    if empty:
        try:
            import pymupdf
        except ImportError:  # pragma: no cover - older PyMuPDF
            import fitz as pymupdf  # type: ignore
        doc = pymupdf.open(str(pdf_path))
        for i in empty:
            alt = doc[i].get_text() or ""
            if alt.strip():
                pages[i] = alt
        engine = "pypdf+pymupdf_fallback"
    return pages, engine


def write_text(stem: str, pages: list[str]) -> Path:
    TEXT_DIR.mkdir(parents=True, exist_ok=True)
    out = TEXT_DIR / f"{stem}.txt"
    out.write_text("".join(f"=== PAGE {n} ===\n{t}\n" for n, t in enumerate(pages, start=1)), encoding="utf-8")
    return out


def step_text() -> dict:
    status = {}
    for src in SOURCES:
        pdf = DISCLOSURE_DIR / src["file"]
        if not pdf.exists():
            status[src["source_id"]] = {"file": src["file"], "text_layer": "missing_file"}
            continue
        pages, engine = extract_pages(pdf)
        empty = [i + 1 for i, t in enumerate(pages) if not t.strip()]
        chars = sum(len(t.strip()) for t in pages)
        if chars == 0:
            layer = "no_text_layer_not_extractable"
        elif empty:
            layer = "partial_text_layer"
        else:
            layer = "full_text_layer"
        out = write_text(pdf.stem, pages)
        status[src["source_id"]] = {
            "file": src["file"], "pages": len(pages), "chars": chars, "empty_pages": empty,
            "text_layer": layer, "engine": engine,
            "text_file": str(out.relative_to(ROOT)).replace("\\", "/"),
        }
    TEXT_DIR.mkdir(parents=True, exist_ok=True)
    (TEXT_DIR / "text_layer_status.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
    return status


def load_pages(text: str) -> list[tuple[int, str]]:
    """Parse the saved text (with page markers) into (page_number, page_text)."""
    chunks = re.split(r"^=== PAGE (\d+) ===\n", text, flags=re.MULTILINE)
    return [(int(chunks[i]), chunks[i + 1]) for i in range(1, len(chunks), 2)]


# ------------------------------------------------------- step 2: hospital universe
def load_hospitals() -> list[dict]:
    """Release TN hospitals plus trauma-directory rows, each with normalised name and district."""
    rows = []
    con = sqlite3.connect(f"file:{RELEASE_DB.as_posix()}?mode=ro", uri=True)
    try:
        for hid, name, district in con.execute(
            "select hospital_id, name_en, district from v2_hospital where state = 'Tamil Nadu'"
        ):
            rows.append({"release_hospital_id": hid, "name": name or "", "district": district or "", "origin": "release"})
    finally:
        con.close()
    if TRAUMA_CSV.exists():
        with TRAUMA_CSV.open(encoding="utf-8", newline="") as f:
            for r in csv.DictReader(f):
                rows.append({"release_hospital_id": None, "name": r.get("hospital_name", ""),
                             "district": r.get("district", ""), "origin": "trauma_directory",
                             "trauma_id": r.get("hospital_id", "")})
    for r in rows:
        r["name_norm"] = _norm(r["name"])
        r["district_norm"] = _norm(r["district"])
    return rows


def resolve_identity(hospitals: list[dict]) -> dict[tuple[str, str], list[dict]]:
    """Index by (normalised name, normalised district). Each key must map to one release id."""
    index: dict[tuple[str, str], list[dict]] = {}
    for h in hospitals:
        if len(h["name_norm"]) < 8 or not h["district_norm"]:
            continue
        index.setdefault((h["name_norm"], h["district_norm"]), []).append(h)
    return index


def find_identity(pages: list[tuple[int, str]], hospitals: list[dict], source_id: str):
    """Return (accepted, review). accepted: dicts with page, quote, release_hospital_id, confidence."""
    index = resolve_identity(hospitals)
    names = {k[0] for k in index}
    by_name: dict[str, list[str]] = {}
    for (n, d) in index:
        by_name.setdefault(n, []).append(d)
    max_n = max((len(n.split()) for n in names), default=1)
    accepted, review = [], []
    for page_no, page_text in pages:
        for line in page_text.splitlines():
            ln = _norm(line)
            if not ln:
                continue
            toks = ln.split()
            found = set()
            for i in range(len(toks)):
                for n in range(1, min(max_n, len(toks) - i) + 1):
                    phrase = " ".join(toks[i:i + n])
                    if phrase in names:
                        found.add(phrase)
            for name in sorted(found, key=len, reverse=True):
                districts = [d for d in by_name[name] if _has_token_phrase(ln, d)]
                quote = line.strip()[:MAX_QUOTE]
                if not districts:
                    review.append({"source_id": source_id, "source_locator": f"page {page_no}", "quote": quote,
                                   "candidate_names": name, "reason": "name matched without district on same line"})
                    continue
                for d in districts:
                    cands = index[(name, d)]
                    ids = {c["release_hospital_id"] for c in cands if c["release_hospital_id"]}
                    if len(cands) != 1 or len(ids) != 1:
                        review.append({"source_id": source_id, "source_locator": f"page {page_no}", "quote": quote,
                                       "candidate_names": name, "reason": "ambiguous name and district"})
                    elif cands[0]["release_hospital_id"] is None:
                        review.append({"source_id": source_id, "source_locator": f"page {page_no}", "quote": quote,
                                       "candidate_names": name, "reason": "trauma-only record, no release id"})
                    else:
                        accepted.append({"page": page_no, "quote": quote,
                                         "release_hospital_id": cands[0]["release_hospital_id"],
                                         "confidence": "high"})
    return accepted, review


# ------------------------------------------------------------ step 3 and 4: fields
def verify_quote(quote: str, page_text: str) -> bool:
    return 0 < len(quote) <= MAX_QUOTE and quote in page_text


def _evid_id(*parts: str) -> str:
    return "ins-" + hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:12]


def build_rows(accepted: list[dict], pages: list[tuple[int, str]], source: dict, vocab: set[str]):
    """Return (evidence_rows, numeric_rows, unmapped, refused) for accepted identity lines."""
    page_map = dict(pages)
    evidence, numeric, unmapped, refused = [], [], [], []
    for acc in accepted:
        page_text = page_map[acc["page"]]
        quote = acc["quote"]
        if not verify_quote(quote, page_text):
            refused.append({"source_id": source["source_id"], "page": acc["page"], "reason": "quote not in saved text"})
            continue
        locator = f"page {acc['page']}"
        base = {
            "release_hospital_id": acc["release_hospital_id"],
            "source_id": source["source_id"],
            "source_locator": locator,
            "quote": quote,
            "source_date": source["date"],
            "licence_status": LICENCE_STATUS,
            "identity_confidence": acc["confidence"],
        }
        for field, pat in NUMERIC_PATTERNS.items():
            m = pat.search(quote)
            if m:
                value = m.group(1).replace(",", "")
                numeric.append({**base, "evidence_id": _evid_id(source["source_id"], locator, quote, field),
                                "numeric_field": field, "value": value})
        if ADDRESS_PATTERN.search(quote):
            m = ADDRESS_PATTERN.search(quote)
            evidence.append({**base, "evidence_id": _evid_id(source["source_id"], locator, quote, "address"),
                             "capability_code": "", "field": "address", "value": m.group(1).strip()})
        for code, pat in CAPABILITY_PATTERNS.items():
            if not pat.search(quote):
                continue
            if code not in vocab:
                unmapped.append({"source_id": source["source_id"], "page": acc["page"], "term": code})
                continue
            evidence.append({**base, "evidence_id": _evid_id(source["source_id"], locator, quote, code),
                             "capability_code": code, "field": "", "value": "stated"})
        if re.search(r"\bNABH\b|\bNABL\b|\bJCI\b|accredit", quote, re.IGNORECASE):
            unmapped.append({"source_id": source["source_id"], "page": acc["page"], "term": "accreditation"})
    return evidence, numeric, unmapped, refused


def write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)


def main() -> int:
    status = step_text()
    vocab = load_vocab()
    hospitals = load_hospitals()
    all_ev, all_num, all_review, summary = [], [], [], {}
    for src in SOURCES:
        st = status.get(src["source_id"], {})
        if st.get("text_layer") in (None, "missing_file", "no_text_layer_not_extractable"):
            summary[src["source_id"]] = {"text_layer": st.get("text_layer"), "accepted_lines": 0, "rows": 0}
            continue
        text = (TEXT_DIR / f"{Path(src['file']).stem}.txt").read_text(encoding="utf-8")
        pages = load_pages(text)
        accepted, review = find_identity(pages, hospitals, src["source_id"])
        ev, num, unmapped, refused = build_rows(accepted, pages, src, vocab)
        all_ev += ev
        all_num += num
        all_review += review
        summary[src["source_id"]] = {
            "text_layer": st["text_layer"], "accepted_lines": len(accepted), "review_lines": len(review),
            "capability_rows": len(ev), "numeric_rows": len(num), "unmapped_terms": len(unmapped),
            "refused_quotes": len(refused), "licence_status": LICENCE_STATUS,
        }
    # Evidence rows must carry a licence status and a verified quote.
    for r in all_ev + all_num:
        assert r["licence_status"], "licence status missing"
    write_csv(EVIDENCE_CSV, EVIDENCE_FIELDS, all_ev)
    write_csv(NUMERIC_CSV, NUMERIC_FIELDS, all_num)
    write_csv(REVIEW_CSV, REVIEW_FIELDS, all_review)
    summary["_totals"] = {
        "tamil_nadu_hospital_candidates": len(hospitals), "evidence_rows": len(all_ev),
        "numeric_rows": len(all_num), "review_rows": len(all_review),
        "hospitals_with_icu_or_specialist_evidence": len({r["release_hospital_id"] for r in all_ev
                                                         if r["capability_code"] in vocab}),
    }
    SUMMARY_JSON.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
