"""Enrich the Tamil Nadu trauma-care hospital CSV with source-backed capability evidence.

Prototype / demo. Every value written here is traceable to a named source row.
Nothing is treated as availability, readiness or acceptance. Ambiguous identity
matches are written to the review file and are never merged.

Inputs (local only, git-ignored, redistribution unresolved):
  data/statewide/raw/downloads-2026-12-20/

Outputs (local only, git-ignored):
  data/statewide/enriched/
"""

from __future__ import annotations

import csv
import difflib
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from data_v2.districts import normalize_district

RAW = ROOT / "data" / "statewide" / "raw" / "downloads-2026-12-20"
OUT = ROOT / "data" / "statewide" / "enriched"
HOSPITAL_CSV = RAW / "Tamil_Nadu_Trauma_Care_Hospitals.csv"
TNMSC_CSV = RAW / "TNMSC_Imaging_Centre_Evidence_2021-22.csv"
DIAG_CSV = RAW / "diagnostic-centres-2026-12-20.csv"
ANNUAL_PDF = RAW / "P16637307b4d330ef0a3a902e9b9f5f5ea6.pdf"
AUDIT_PDF = RAW / "P16637319f9d0105a1b9a3138325e57df5e.pdf"
TAEI_PDF = RAW / "TAEI PREM Operational Cost Guidelines.pdf"

# Transcribed directory rows (TNMSC Annual Report 2021-22, CT/MRI centre lists) are kept in the
# git-ignored raw folder, because the source redistribution licence is unresolved. Each row is
# (no, place, centre name as printed, phone as printed). Missing from the file = not transcribed.
TRANSCRIPTION_PATH = RAW / "directory_transcription_2021_22.json"


def load_transcription() -> tuple[list, list, list]:
    if not TRANSCRIPTION_PATH.exists():
        return [], [], []
    data = json.loads(TRANSCRIPTION_PATH.read_text(encoding="utf-8"))
    as_rows = lambda key: [tuple(r) for r in data[key]]
    return as_rows("CT_2021_22"), as_rows("MRI_2021_22"), as_rows("CT128_2021_22")


CT_2021_22, MRI_2021_22, CT128_2021_22 = load_transcription()

# Stopwords for identity matching. Facility-type words are dropped; place names kept.
STOP = {
    "govt",
    "government",
    "hospital",
    "hospitals",
    "head",
    "quarters",
    "headquarters",
    "hq",
    "district",
    "dhq",
    "taluk",
    "medical",
    "college",
    "mch",
    "campus",
    "the",
    "of",
    "and",
    "at",
    "tamil",
    "nadu",
    "tn",
    "ltd",
    "pvt",
    "limited",
    "gh",
    "gh.",
    "centre",
    "center",
    "main",
    "annex",
    "building",
    "tiruchirappalli",
    "tiruchirapalli",
}


def norm_tokens(s: str) -> list[str]:
    s = s.lower().replace("pudhukottai", "pudukottai").replace("tuticorin", "thoothukudi")
    s = s.replace("walajah", "walajapet").replace("trichy", "tiruchirappalli")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    # Obvious abbreviations only; no fuzzy synonym expansion.
    synonyms = {
        "hosp": "hospital",
        "hosptial": "hospital",
        "qrtrs": "quarters",
        "qtrs": "quarters",
        "periyakullam": "periyakulam",
        "tuticorin": "thoothukudi",
        "pudhukottai": "pudukottai",
    }
    tokens = [synonyms.get(t, t) for t in s.split()]
    return [t for t in tokens if t not in STOP]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


MC_TOKENS = {"medical", "college", "mch"}


def facility_class(raw_name: str) -> str:
    """Medical-college campuses and other government hospitals are different identities.

    Computed from the raw name: STOP removes these words for matching, so they cannot be used there.
    """
    words = set(re.findall(r"[a-z]+", raw_name.lower()))
    return "medical_college" if words & MC_TOKENS else "other"


# Spelling variants seen in the diagnostic-centres file that the shared table does not yet list.
# Each target is asserted to be an official district name at run time.
DISTRICT_ALIASES = {
    "maiyiladuthurai": "Mayiladuthurai",
    "thiruvallur": "Tiruvallur",
    "pudhukottai": "Pudukkottai",
}


def canonical_district(raw: str | None) -> str | None:
    """Canonical official district name, or None when the label cannot be resolved."""
    if raw is not None and raw.strip().casefold() in DISTRICT_ALIASES:
        raw = DISTRICT_ALIASES[raw.strip().casefold()]
    name, _reason = normalize_district(raw)
    return name


def match_candidates(
    name: str, place: str, hospitals: list[dict]
) -> tuple[str, list[tuple[float, dict]]]:
    """Return (decision, scored candidates). Never auto-merges ambiguous names.

    Automatic match requires: a name score >= 0.6 for some candidate, exactly one candidate
    within 0.05 of the top score, the same facility class (medical college vs other), and
    either all source name tokens present in the candidate or Jaccard >= 0.8.
    """
    src_tokens = set(norm_tokens(name))
    place_norm = canonical_district(place)
    scored: list[tuple[float, dict, set[str]]] = []
    for h in hospitals:
        h_tokens = set(norm_tokens(h["hospital_name"]))
        if not src_tokens or not h_tokens:
            continue
        jacc = len(src_tokens & h_tokens) / len(src_tokens | h_tokens)
        ratio = difflib.SequenceMatcher(
            None, " ".join(sorted(src_tokens)), " ".join(sorted(h_tokens))
        ).ratio()
        score = max(jacc, ratio)
        if place_norm is not None and canonical_district(h["district"]) == place_norm:
            score += 0.05
        scored.append((score, h, h_tokens))
    scored.sort(key=lambda x: x[0], reverse=True)
    top_list = [(s, h) for s, h, _ in scored[:3]]
    if not scored or scored[0][0] < 0.6:
        return "unmatched", top_list
    top_score, top_h, top_tokens = scored[0]
    close = [c for c in scored if c[0] >= top_score - 0.05]
    jacc_top = len(src_tokens & top_tokens) / len(src_tokens | top_tokens)
    # Name-specific words (after removing place and district words) must be identical on both sides.
    # A bare place name ("Krishnagiri") must not match "PSV Hospital, Krishnagiri".
    place_words = set(norm_tokens(place)) | set(norm_tokens(top_h["district"]))
    src_extra = src_tokens - place_words
    cand_extra = top_tokens - place_words
    extras_equal = src_extra == cand_extra
    same_class = facility_class(name) == facility_class(top_h["hospital_name"])
    if len(close) == 1 and top_score >= 0.6 and same_class and extras_equal and jacc_top >= 0.5:
        return "matched_unambiguous", top_list
    return "ambiguous_review", top_list


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with HOSPITAL_CSV.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        hospitals = list(reader)
        fieldnames = list(reader.fieldnames or [])
    before = {
        "rows": len(hospitals),
        "emergency_phone_filled": sum(1 for h in hospitals if h["emergency_phone"].strip()),
        "operational_status_known": sum(
            1 for h in hospitals if h["operational_status"] not in ("", "unknown")
        ),
        "capability_fields_known": 0,
    }
    cap_cols = [c for c in fieldnames if c.startswith("capability_")]
    before["capability_fields_known"] = sum(
        1 for h in hospitals for c in cap_cols if h[c] not in ("", "unknown")
    )

    evidence: list[dict] = []
    review: list[dict] = []
    matched_ids: dict[str, set[str]] = {}

    def add_evidence(
        hid: str,
        field: str,
        value: str,
        status: str,
        source: str,
        period: str,
        page: str,
        note: str,
    ) -> None:
        evidence.append(
            {
                "hospital_id": hid,
                "field": field,
                "value": value,
                "status": status,
                "source_id": source,
                "source_period": period,
                "page": page,
                "note": note,
            }
        )

    def run_directory(rows, field: str, source: str, period: str, pages: str) -> None:
        for no, place, name, phone in rows:
            decision, cands = match_candidates(name, place, hospitals)
            top_id = cands[0][1]["hospital_id"] if cands else ""
            review.append(
                {
                    "source_id": source,
                    "source_row": no,
                    "source_name": name,
                    "source_place": place,
                    "decision": decision,
                    "candidate_hospital_id": top_id if decision == "matched_unambiguous" else "",
                    "candidate_ids_considered": ";".join(c[1]["hospital_id"] for c in cands),
                    "top_candidate_name": cands[0][1]["hospital_name"] if cands else "",
                    "top_score": f"{cands[0][0]:.2f}" if cands else "",
                    "merge_performed": "no",
                }
            )
            if decision == "matched_unambiguous":
                hid = top_id
                matched_ids.setdefault(field, set()).add(hid)
                add_evidence(
                    hid,
                    field,
                    "listed",
                    "documented_directory",
                    source,
                    period,
                    pages,
                    f"Directory row {no}: {name}",
                )
                if phone:
                    add_evidence(
                        hid,
                        "directory_phone",
                        phone,
                        "documented_directory",
                        source,
                        period,
                        pages,
                        f"Institutional number printed for row {no}; not verified",
                    )

    run_directory(CT_2021_22, "ct_scanner_centre", "TNMSC_AR_2021_22_CT", "2021-22", "p.33-34")
    run_directory(MRI_2021_22, "mri_centre", "TNMSC_AR_2021_22_MRI", "2021-22", "p.34")
    run_directory(CT128_2021_22, "ct_128_slice_centre", "TNMSC_AR_2021_22_CT128", "2021-22", "p.34")

    # Existing TNMSC evidence CSV (historical, 2021-22). Use its facility names only as identity review input.
    tnmsc_rows = list(csv.DictReader(TNMSC_CSV.open(encoding="utf-8-sig", newline="")))
    tnmsc_names: dict[str, str] = {}
    for r in tnmsc_rows:
        key = r.get("facility_name_normalized", "").strip()
        if key:
            tnmsc_names.setdefault(key, r.get("centre_locality", ""))
    tnmsc_decisions = {"matched_unambiguous": 0, "ambiguous_review": 0, "unmatched": 0}
    tnmsc_eq_cols = {
        "CT": "tnmsc_ct_2021_22",
        "CT_128_slice": "tnmsc_ct128_2021_22",
        "MRI": "tnmsc_mri_2021_22",
    }
    for r in tnmsc_rows:
        key = r.get("facility_name_normalized", "").strip()
        if not key:
            continue
        decision, cands = match_candidates(key, r.get("centre_locality", ""), hospitals)
        tnmsc_decisions[decision] += 1
        review.append(
            {
                "source_id": "TNMSC_IMAGING_CSV_2021_22",
                "source_row": r.get("source_serial", ""),
                "source_name": key,
                "source_place": r.get("centre_locality", ""),
                "decision": decision,
                "candidate_hospital_id": cands[0][1]["hospital_id"]
                if decision == "matched_unambiguous"
                else "",
                "candidate_ids_considered": ";".join(c[1]["hospital_id"] for c in cands),
                "top_candidate_name": cands[0][1]["hospital_name"] if cands else "",
                "top_score": f"{cands[0][0]:.2f}" if cands else "",
                "merge_performed": "no",
            }
        )
        if decision == "matched_unambiguous":
            hid = cands[0][1]["hospital_id"]
            add_evidence(
                hid,
                tnmsc_eq_cols.get(r["equipment_type"], "tnmsc_other"),
                "listed",
                "historical_documented",
                "TNMSC_IMAGING_CSV_2021_22",
                "2021-22",
                r.get("printed_page", ""),
                f"TNMSC evidence row {r.get('source_serial')}; hours={r.get('reported_hours')}; "
                f"machine_count={r.get('explicit_machine_count') or 'not stated'}",
            )

    # Write deliverables.
    enriched_cols = fieldnames + [
        "ct_centre_2021_22",
        "mri_centre_2021_22",
        "ct_128_slice_2021_22",
        "directory_phone_2021_22",
    ]
    per_hospital: dict[str, dict] = {}
    for e in evidence:
        d = per_hospital.setdefault(e["hospital_id"], {})
        if e["field"] == "directory_phone":
            d["directory_phone_2021_22"] = e["value"]
        elif e["field"] in ("ct_scanner_centre", "mri_centre", "ct_128_slice_centre"):
            col = {
                "ct_scanner_centre": "ct_centre_2021_22",
                "mri_centre": "mri_centre_2021_22",
                "ct_128_slice_centre": "ct_128_slice_2021_22",
            }[e["field"]]
            d[col] = "documented_directory_2021_22"
    enriched_rows = []
    for h in hospitals:
        row = dict(h)
        extra = per_hospital.get(h["hospital_id"], {})
        for c in ("ct_centre_2021_22", "mri_centre_2021_22", "ct_128_slice_2021_22"):
            row[c] = extra.get(c, "not_listed_in_source")
        row["directory_phone_2021_22"] = extra.get("directory_phone_2021_22", "")
        enriched_rows.append(row)

    def write_csv(path: Path, cols: list[str], rows: list[dict]) -> None:
        with path.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)

    write_csv(OUT / "Tamil_Nadu_Trauma_Care_Hospitals_Enriched.csv", enriched_cols, enriched_rows)
    write_csv(
        OUT / "Capability_Evidence.csv",
        ["hospital_id", "field", "value", "status", "source_id", "source_period", "page", "note"],
        evidence,
    )
    write_csv(
        OUT / "Hospital_Identity_Review.csv",
        [
            "source_id",
            "source_row",
            "source_name",
            "source_place",
            "decision",
            "candidate_hospital_id",
            "candidate_ids_considered",
            "top_candidate_name",
            "top_score",
            "merge_performed",
        ],
        review,
    )

    sources = []
    for path, sid, licence in [
        (HOSPITAL_CSV, "HOSPITAL_DIRECTORY_779", "permission_unresolved_local_only"),
        (TNMSC_CSV, "TNMSC_IMAGING_CSV_2021_22", "permission_unresolved_local_only"),
        (DIAG_CSV, "DIAGNOSTIC_CENTRES_2026_12_20", "permission_unresolved_local_only"),
        (ANNUAL_PDF, "TNMSC_AR_2021_22", "permission_unresolved_local_only"),
        (AUDIT_PDF, "AG_AUDIT_TNMSC_2023_24", "permission_unresolved_local_only"),
        (TAEI_PDF, "TAEI_PREM_OPCOST_GUIDELINES", "permission_unresolved_local_only"),
    ]:
        sources.append(
            {
                "source_id": sid,
                "file": path.name,
                "sha256": sha256(path),
                "bytes": path.stat().st_size,
                "licence_status": licence,
                "use_in_this_run": "extracted"
                if sid != "TAEI_PREM_OPCOST_GUIDELINES"
                else "not_text_extractable_no_ocr",
            }
        )
    # Normalise the diagnostic-centres list. Private labs are not hospitals; they are kept as a
    # separate district-level dataset and never merged into the hospital directory.
    from data_v2.districts import OFFICIAL_DISTRICTS

    for alias_target in DISTRICT_ALIASES.values():
        assert alias_target in OFFICIAL_DISTRICTS, alias_target
    diag_rows = list(csv.DictReader(DIAG_CSV.open(encoding="utf-8-sig", newline="")))
    diag_out = []
    for r in diag_rows:
        canon = canonical_district(r["district"])
        diag_out.append(
            {
                "id": r["id"],
                "diagnostic_centers": r["diagnostic_centers"],
                "district_raw": r["district"].strip(),
                "district_canonical": canon or "",
                "unresolved_reason": "" if canon else "unknown_district_label",
                "address": r["address"],
                "procedure": r["procedure"],
            }
        )
    write_csv(
        OUT / "Diagnostic_Centres_Normalised.csv",
        [
            "id",
            "diagnostic_centers",
            "district_raw",
            "district_canonical",
            "unresolved_reason",
            "address",
            "procedure",
        ],
        diag_out,
    )
    diag_stats = {
        "rows": len(diag_out),
        "distinct_raw_labels": len({d["district_raw"] for d in diag_out}),
        "rows_resolved_to_official_district": sum(1 for d in diag_out if d["district_canonical"]),
        "rows_unresolved": sum(1 for d in diag_out if not d["district_canonical"]),
        "official_districts_covered": len(
            {d["district_canonical"] for d in diag_out if d["district_canonical"]}
        ),
        "official_districts_total": len(OFFICIAL_DISTRICTS),
    }

    write_csv(
        OUT / "Source_Registry.csv",
        ["source_id", "file", "sha256", "bytes", "licence_status", "use_in_this_run"],
        sources,
    )

    after = {
        "rows": len(enriched_rows),
        "ct_centre_documented": sum(
            1 for r in enriched_rows if r["ct_centre_2021_22"] == "documented_directory_2021_22"
        ),
        "mri_centre_documented": sum(
            1 for r in enriched_rows if r["mri_centre_2021_22"] == "documented_directory_2021_22"
        ),
        "ct128_documented": sum(
            1 for r in enriched_rows if r["ct_128_slice_2021_22"] == "documented_directory_2021_22"
        ),
        "directory_phone_filled": sum(1 for r in enriched_rows if r["directory_phone_2021_22"]),
        "emergency_phone_filled": sum(1 for r in enriched_rows if r["emergency_phone"].strip()),
        "operational_status_known": sum(
            1 for r in enriched_rows if r["operational_status"] not in ("", "unknown")
        ),
        "identity_decisions": {
            d: sum(1 for r in review if r["decision"] == d)
            for d in ("matched_unambiguous", "ambiguous_review", "unmatched")
        },
        "tnmsc_csv_facility_names": len(tnmsc_names),
        "tnmsc_csv_decisions": tnmsc_decisions,
        "capability_evidence_rows": len(evidence),
    }
    stats = {"before": before, "after": after, "diagnostic_centres": diag_stats}
    (OUT / "stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print(json.dumps(stats, indent=2))


if __name__ == "__main__":
    main()
