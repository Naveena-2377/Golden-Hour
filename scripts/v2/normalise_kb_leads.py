"""Build the local staging table of knowledge-base (KB) capability leads. Owner: M2 (WS1).

Reads the KB CSV packs (final, plus partial which is a subset of final), maps each evidence row to one lead,
resolves identity only through the release_link table of the enrichment overlay, and cleans district, phone and
coordinate fields. Writes local (git-ignored) staging files under data/statewide/staging/.

Rules (conservative; see docs and the quality report it writes):
- Every lead is verification_status 'unverified_lead'. A claim is only promoted when a verbatim quote from a saved
  snapshot is recorded; this script never promotes a row.
- current_operational_status is never inferred. It is always written as 'unknown'.
- capability_code must be a code in config/v2/capabilities.yaml, or an alias target in config/v2/aliases.yaml.
  Anything else is written as 'unmapped_code' (the raw code is kept in raw_capability_code).
- Identity: the NK48 id maps to a release hospital only through overlay release_link (nk48_source_row link). The
  release name and district must agree with the trauma export. Otherwise the lead is ambiguous or unmatched and
  release_hospital_id is left blank.
- Exact duplicate claims (same hospital, source, raw code, claim, quantity and unit) collapse to one lead. All
  original evidence ids are kept in evidence_ids.

Usage (repository root; the KB directory is the extracted review folder, not part of the repo):

    .venv/Scripts/python.exe -I scripts/v2/normalise_kb_leads.py --kb-dir <folder with final/ and partial/>

Inputs:  <kb-dir>/final, <kb-dir>/partial, data/statewide/enriched/overlay.sqlite, data/out/golden-v2.db,
         config/v2/capabilities.yaml, config/v2/aliases.yaml
Outputs: data/statewide/staging/kb_leads.csv, kb_coordinates_clean.csv, kb_contacts_clean.csv,
         kb_verification_sample.csv, kb_quality_report.md
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import re
import sqlite3
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

LEAD_COLUMNS = [
    "lead_id",
    "source_pack",
    "kb_hospital_id",
    "release_hospital_id",
    "identity_status",
    "identity_basis",
    "kb_hospital_name",
    "district",
    "district_raw",
    "capability_code",
    "raw_capability_code",
    "code_resolution",
    "claim_text",
    "claim_polarity",
    "evidence_type",
    "source_id",
    "source_url",
    "source_locator",
    "source_retrieval_status",
    "quantity",
    "unit",
    "observation_period",
    "verification_status",
    "verbatim_quote",
    "current_operational_status",
    "limitations",
    "evidence_ids",
    "evidence_id_count",
    "in_partial_pack",
    "identity_match_method",
]

IDENTITY_MATCHED = "matched_high"
IDENTITY_AMBIGUOUS = "ambiguous"
IDENTITY_UNMATCHED = "unmatched"
VERIFICATION_DEFAULT = "unverified_lead"
UNMAPPED_CODE = "unmapped_code"
STATUS_UNKNOWN = "unknown"

# Approximate Tamil Nadu extent in WGS84. A point outside it is flagged for review, not corrected.
TN_LAT_MIN, TN_LAT_MAX = 8.07, 13.56
TN_LON_MIN, TN_LON_MAX = 76.23, 80.35
RELEASE_DISTANCE_FLAG_M = 1000.0

# Spellings seen in the KB and the NK-48 export, mapped to the release district name (casefolded keys).
DISTRICT_ALIASES = {
    "tiruchirapalli": "Tiruchirappalli",
    "tuticorin": "Thoothukudi",
    "sivagangai": "Sivaganga",
    "pudukottai": "Pudukkottai",
    "chengalpet": "Chengalpattu",
    "tirupattur": "Tirupathur",
    "nilgiris": "The Nilgiris",
}

PHONE_RE = re.compile(r"\D")


# ---------------------------------------------------------------- normalisation helpers


def norm_ws(value: str | None) -> str:
    """Unicode NFKC, no-break spaces to spaces, collapsed whitespace."""
    text = unicodedata.normalize("NFKC", value or "").replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def norm_key(value: str | None) -> str:
    return norm_ws(value).casefold()


def clean_district(raw: str | None, canonical: dict[str, str]) -> tuple[str, str]:
    """Return (district, how). canonical maps casefolded release district -> release spelling.

    how is blank, alias (known spelling variant), canonical (exact release spelling), case_or_space (only
    whitespace or case differed) or unknown (kept as cleaned text and flagged).
    """
    cleaned = norm_ws(raw)
    if not cleaned:
        return "", "blank"
    key = cleaned.casefold()
    if key in DISTRICT_ALIASES:
        return DISTRICT_ALIASES[key], "alias"
    if key in canonical:
        name = canonical[key]
        return name, ("canonical" if name == cleaned else "case_or_space")
    return cleaned, "unknown"


def digits_only(raw: str | None) -> str:
    return PHONE_RE.sub("", raw or "")


def parse_float(raw: str | None) -> float | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def in_tn_bbox(lat: float | None, lon: float | None) -> bool:
    if lat is None or lon is None:
        return False
    return TN_LAT_MIN <= lat <= TN_LAT_MAX and TN_LON_MIN <= lon <= TN_LON_MAX


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


# ---------------------------------------------------------------- config and inputs


def load_code_catalogue(config_dir: Path) -> tuple[set[str], dict[str, str]]:
    """Capability codes plus alias source_flag -> target. Only non-null targets that are real codes count."""
    import yaml

    caps = yaml.safe_load((config_dir / "capabilities.yaml").read_text(encoding="utf-8"))
    codes = {c["code"] for c in caps["capabilities"]}
    aliases = yaml.safe_load((config_dir / "aliases.yaml").read_text(encoding="utf-8"))
    alias_map = {}
    for entry in aliases.get("tpa_flags", []):
        target = entry.get("target")
        if target and target in codes:
            alias_map[entry["source_flag"]] = target
    for entry in aliases.get("source_code_aliases", []):
        target = entry.get("target")
        if target and target in codes:
            alias_map[entry["source_code"]] = target
    return codes, alias_map


def resolve_code(raw: str, codes: set[str], alias_map: dict[str, str]) -> tuple[str, str]:
    """Return (capability_code, resolution). Never returns a code outside the catalogue."""
    if raw in codes:
        return raw, "capability"
    if raw in alias_map and alias_map[raw] in codes:
        return alias_map[raw], "alias"
    return UNMAPPED_CODE, "unmapped"


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, columns: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="raise")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def load_release_links(overlay_path: Path) -> tuple[dict[str, str], str]:
    """Overlay release_link (KB NK48 id -> release hospital id), read through the loader's own state check."""
    from api.v2.enrichment import STATE_CONFIGURED, load_overlay

    index = load_overlay(overlay_path)
    if index.state != STATE_CONFIGURED:
        raise SystemExit(f"overlay not usable (state={index.state}): {overlay_path}")
    uri = overlay_path.resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        rows = con.execute("SELECT hospital_id, release_hospital_id FROM release_link").fetchall()
    finally:
        con.close()
    return dict(rows), index.release_dataset_version or ""


def load_release_hospitals(db_path: Path) -> dict[str, dict[str, Any]]:
    uri = db_path.resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        con.row_factory = sqlite3.Row
        rows = con.execute("SELECT hospital_id, name_en, district, lat, lon FROM v2_hospital").fetchall()
    finally:
        con.close()
    return {r["hospital_id"]: dict(r) for r in rows}


# ---------------------------------------------------------------- core transforms (pure, testable)


def merge_packs(
    final_rows: list[dict[str, str]], partial_rows: list[dict[str, str]]
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Final is the newer pack and wins. Partial rows whose evidence_id already exists are dropped as duplicates."""
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for row in final_rows:
        eid = row["evidence_id"]
        if eid in merged:
            continue
        merged[eid] = {**row, "source_pack": "final", "in_partial_pack": False}
        order.append(eid)
    partial_dupes = 0
    partial_only = 0
    partial_ids = set()
    for row in partial_rows:
        eid = row["evidence_id"]
        partial_ids.add(eid)
        if eid in merged:
            partial_dupes += 1
            merged[eid]["in_partial_pack"] = True
            continue
        merged[eid] = {**row, "source_pack": "partial", "in_partial_pack": True}
        order.append(eid)
        partial_only += 1
    rows = [merged[eid] for eid in order]
    stats = {
        "final_rows": len(final_rows),
        "partial_rows": len(partial_rows),
        "partial_rows_already_in_final": partial_dupes,
        "partial_only_rows_added": partial_only,
        "rows_after_pack_merge": len(rows),
    }
    return rows, stats


def identity_for(
    kb_hospital_id: str,
    trauma: dict[str, dict[str, str]],
    links: dict[str, str],
    release: dict[str, dict[str, Any]],
    link_fanin: Counter,
    district_canon: dict[str, str],
) -> dict[str, Any]:
    """Decide identity for one KB hospital. Only matched_high sets release_hospital_id."""
    out: dict[str, Any] = {"release_hospital_id": "", "identity_status": IDENTITY_UNMATCHED}
    t = trauma.get(kb_hospital_id)
    if t is None:
        out["identity_basis"] = "kb_id_not_in_trauma_export"
        return out
    out["kb_name"] = norm_ws(t.get("hospital_name"))
    out["district"], _ = clean_district(t.get("district"), district_canon)
    release_id = links.get(kb_hospital_id)
    if not kb_hospital_id.startswith("NK48-") or not release_id:
        out["identity_basis"] = "no_nk48_release_link"
        return out
    rel = release.get(release_id)
    if rel is None:
        out["identity_basis"] = "release_link_points_to_missing_hospital"
        return out
    if link_fanin[release_id] > 1:
        out["identity_status"] = IDENTITY_AMBIGUOUS
        out["identity_basis"] = "release_id_linked_from_multiple_kb_ids"
        return out
    if (t.get("identity_review_required") or "").strip().lower() == "true":
        out["identity_status"] = IDENTITY_AMBIGUOUS
        out["identity_basis"] = "trauma_export_identity_review_required"
        return out
    if norm_key(t.get("hospital_name")) != norm_key(rel.get("name_en")):
        out["identity_status"] = IDENTITY_AMBIGUOUS
        out["identity_basis"] = "name_disagrees_with_release"
        return out
    rel_district, _ = clean_district(rel.get("district"), district_canon)
    if out["district"] != rel_district:
        out["identity_status"] = IDENTITY_AMBIGUOUS
        out["identity_basis"] = "district_disagrees_with_release"
        return out
    out["identity_status"] = IDENTITY_MATCHED
    out["identity_basis"] = "name+district+nk48"
    out["release_hospital_id"] = release_id
    return out


def build_leads(
    evidence: list[dict[str, Any]],
    trauma: dict[str, dict[str, str]],
    links: dict[str, str],
    release: dict[str, dict[str, Any]],
    sources: dict[str, dict[str, str]],
    codes: set[str],
    alias_map: dict[str, str],
    district_canon: dict[str, str],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Collapse evidence rows into leads and attach identity, code, district and source fields."""
    link_fanin = Counter(links.values())
    identity_cache: dict[str, dict[str, Any]] = {}
    groups: dict[tuple, dict[str, Any]] = {}
    order: list[tuple] = []
    for row in evidence:
        hid = row["hospital_id"].strip()
        key = (
            hid,
            row["source_id"].strip(),
            row["capability_code"].strip(),
            norm_ws(row["claim"]),
            norm_ws(row.get("quantity")),
            norm_ws(row.get("unit")),
        )
        if key not in groups:
            groups[key] = {"rows": [], "first": row}
            order.append(key)
        groups[key]["rows"].append(row)

    leads: list[dict[str, Any]] = []
    for number, key in enumerate(order, start=1):
        group = groups[key]
        first = group["first"]
        hid = key[0]
        if hid not in identity_cache:
            identity_cache[hid] = identity_for(hid, trauma, links, release, link_fanin, district_canon)
        ident = identity_cache[hid]
        raw_code = key[2]
        code, resolution = resolve_code(raw_code, codes, alias_map)
        source = sources.get(key[1], {})
        evidence_ids = [r["evidence_id"] for r in group["rows"]]
        packs = {r["source_pack"] for r in group["rows"]}
        polarity = "limitation" if first["evidence_type"] == "explicit_limitation" else "positive"
        leads.append(
            {
                "lead_id": f"KBL-{number:05d}",
                "source_pack": "final" if "final" in packs else "partial",
                "kb_hospital_id": hid,
                "release_hospital_id": ident.get("release_hospital_id", ""),
                "identity_status": ident["identity_status"],
                "identity_basis": ident["identity_basis"],
                "kb_hospital_name": ident.get("kb_name", ""),
                "district": ident.get("district", ""),
                "district_raw": (trauma.get(hid) or {}).get("district", ""),
                "capability_code": code,
                "raw_capability_code": raw_code,
                "code_resolution": resolution,
                "claim_text": norm_ws(first["claim"]),
                "claim_polarity": polarity,
                "evidence_type": first["evidence_type"],
                "source_id": key[1],
                "source_url": first["source_url"].strip(),
                "source_locator": norm_ws(first["source_locator"]),
                "source_retrieval_status": source.get("retrieval_status", ""),
                "quantity": key[4],
                "unit": key[5],
                "observation_period": first.get("observation_period", ""),
                "verification_status": VERIFICATION_DEFAULT,
                "verbatim_quote": "",
                "current_operational_status": STATUS_UNKNOWN,
                "limitations": norm_ws(first.get("limitations")),
                "evidence_ids": ";".join(evidence_ids),
                "evidence_id_count": len(evidence_ids),
                "in_partial_pack": any(r.get("in_partial_pack") in (True, "True") for r in group["rows"]),
                "identity_match_method": first.get("identity_match_method", ""),
            }
        )
    stats = {"evidence_rows_in": len(evidence), "leads_out": len(leads), "duplicate_rows_collapsed": len(evidence) - len(leads)}
    return leads, stats


def clean_coordinates(
    rows: list[dict[str, str]], release: dict[str, dict[str, Any]], links: dict[str, str]
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    point_counts = Counter()
    parsed: list[tuple[dict[str, str], float | None, float | None]] = []
    for row in rows:
        lat, lon = parse_float(row.get("latitude")), parse_float(row.get("longitude"))
        parsed.append((row, lat, lon))
        if lat is not None and lon is not None:
            point_counts[(round(lat, 6), round(lon, 6))] += 1
    out = []
    flags_count: Counter = Counter()
    for row, lat, lon in parsed:
        flags = []
        if lat is None or lon is None:
            flags.append("missing_coordinates")
        else:
            if not in_tn_bbox(lat, lon):
                flags.append("outside_tn_bbox")
            if point_counts[(round(lat, 6), round(lon, 6))] > 1:
                flags.append("duplicate_coordinate_pair")
            if (row.get("duplicate_point_count") or "0").strip() not in ("", "0", "1"):
                flags.append("source_shared_point")
            rel = release.get(links.get(row["hospital_id"], ""))
            if rel and rel.get("lat") is not None and rel.get("lon") is not None:
                distance = haversine_m(lat, lon, float(rel["lat"]), float(rel["lon"]))
                if distance > RELEASE_DISTANCE_FLAG_M:
                    flags.append(f"release_distance_gt_{int(RELEASE_DISTANCE_FLAG_M)}m")
        for flag in flags:
            flags_count[flag] += 1
        out.append(
            {
                "kb_hospital_id": row["hospital_id"],
                "release_hospital_id": links.get(row["hospital_id"], ""),
                "latitude": "" if lat is None else f"{lat:.6f}",
                "longitude": "" if lon is None else f"{lon:.6f}",
                "source_id": row.get("source_id", ""),
                "coordinate_status_raw": row.get("coordinate_status", ""),
                "flags": ";".join(flags),
                "flag_count": len(flags),
            }
        )
    return out, dict(flags_count)


def clean_contacts(
    contacts: list[dict[str, str]], trauma: dict[str, dict[str, str]]
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    out: list[dict[str, Any]] = []
    seen: set[tuple] = set()
    removed = 0
    for row in contacts:
        key = (row["hospital_id"], row["contact_type"], norm_ws(row["value"]))
        if key in seen:
            removed += 1
            continue
        seen.add(key)
        out.append(_contact_row(row["hospital_id"], row["contact_type"], row["value"], row["source_id"],
                                row.get("source_locator", ""), row.get("verification", ""),
                                row.get("telephone_verified", ""), row.get("current_status", "")))
    for hid, t in trauma.items():
        phone = (t.get("emergency_phone") or "").strip()
        if phone:
            out.append(_contact_row(hid, "emergency_phone", phone, "trauma_export", "emergency_phone column",
                                    "unverified", t.get("phone_verified", ""), STATUS_UNKNOWN))
    return out, {"duplicate_contacts_removed": removed}


def _contact_row(hid, ctype, raw, source, locator, verification, tel_verified, status) -> dict[str, Any]:
    digits = digits_only(raw) if ctype in ("emergency_phone", "telephone", "phone") else ""
    return {
        "kb_hospital_id": hid,
        "contact_type": ctype,
        "value_raw": norm_ws(raw),
        "value_clean": digits if digits else norm_ws(raw),
        "phone_digits": digits,
        "source_label": f"{source} | {locator}" if locator else source,
        "source_id": source,
        "verification": verification,
        "telephone_verified": tel_verified,
        "current_status": status if status else STATUS_UNKNOWN,
    }


def sample_leads(leads: list[dict[str, Any]], n: int, seed: int) -> list[dict[str, Any]]:
    candidates = [lead for lead in leads if lead["source_url"]]
    rng = random.Random(seed)
    return rng.sample(candidates, min(n, len(candidates)))


# ---------------------------------------------------------------- report


def write_report(path: Path, report: dict[str, Any]) -> None:
    lines = ["# Knowledge-base leads: data quality report", "",
             "Generated by scripts/v2/normalise_kb_leads.py. Local only (git-ignored). Every lead is an unverified lead.",
             "", "## Steps (rows before and after)", "", "| Step | Before | After | Note |", "|---|---|---|---|"]
    for step in report["steps"]:
        lines.append(f"| {step['step']} | {step['before']} | {step['after']} | {step['note']} |")
    lines += ["", "## Identity status (leads)", "", "| Status | Leads | Distinct KB hospitals |", "|---|---|---|"]
    for status, (leads_n, hospitals_n) in report["identity"].items():
        lines.append(f"| {status} | {leads_n} | {hospitals_n} |")
    lines += ["", "## Identity basis", "", "| Basis | Leads |", "|---|---|"]
    for basis, count in report["identity_basis"].items():
        lines.append(f"| {basis} | {count} |")
    lines += ["", "## Capability codes", "", f"Mapped to catalogue: {report['codes']['mapped']} leads; "
              f"unmapped_code: {report['codes']['unmapped']} leads.", "",
              "| Raw code | Leads | Resolution |", "|---|---|---|"]
    for raw, (count, resolution) in report["codes"]["by_raw"].items():
        lines.append(f"| {raw} | {count} | {resolution} |")
    lines += ["", "## District normalisation", "", "| Result | Leads |", "|---|---|"]
    for how, count in report["district_how"].items():
        lines.append(f"| {how} | {count} |")
    lines += ["", "## Coordinates (flags)", "", "| Flag | Rows |", "|---|---|"]
    for flag, count in report["coordinate_flags"].items():
        lines.append(f"| {flag} | {count} |")
    lines += ["", "## Contacts", "", f"Phone rows cleaned to digits: {report['phones']}.", ""]
    lines += ["## Verification", "", report.get("verification_note", "Verification sample not yet recorded."), ""]
    lines += ["## Import blockers", ""] + [f"- {b}" for b in report["blockers"]] + [""]
    path.write_text("\n".join(lines), encoding="utf-8")


# ---------------------------------------------------------------- main


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--kb-dir", required=True, type=Path, help="folder that contains final/ and partial/")
    parser.add_argument("--out-dir", type=Path, default=REPO_ROOT / "data" / "statewide" / "staging")
    parser.add_argument("--overlay", type=Path, default=REPO_ROOT / "data" / "statewide" / "enriched" / "overlay.sqlite")
    parser.add_argument("--release-db", type=Path, default=REPO_ROOT / "data" / "out" / "golden-v2.db")
    parser.add_argument("--config-dir", type=Path, default=REPO_ROOT / "config" / "v2")
    parser.add_argument("--sample-size", type=int, default=10)
    parser.add_argument("--seed", type=int, default=20261220)
    args = parser.parse_args(argv)

    final_dir, partial_dir = args.kb_dir / "final", args.kb_dir / "partial"
    final_rows = read_csv(final_dir / "Hospital_Capability_Evidence.csv")
    partial_rows = read_csv(partial_dir / "Hospital_Capability_Evidence.csv")
    trauma_rows = read_csv(final_dir / "Tamil_Nadu_Trauma_Care_Hospitals_Final.csv")
    trauma = {r["hospital_id"]: r for r in trauma_rows}
    sources = {r["source_id"]: r for r in read_csv(final_dir / "Source_Registry.csv")}

    release = load_release_hospitals(args.release_db)
    links, release_version = load_release_links(args.overlay)
    codes, alias_map = load_code_catalogue(args.config_dir)
    district_canon = {norm_key(r["district"]): norm_ws(r["district"]) for r in release.values() if r.get("district")}

    evidence, pack_stats = merge_packs(final_rows, partial_rows)
    leads, lead_stats = build_leads(evidence, trauma, links, release, sources, codes, alias_map, district_canon)
    coords, coord_flags = clean_coordinates(read_csv(final_dir / "Hospital_Coordinates.csv"), release, links)
    contacts, contact_stats = clean_contacts(read_csv(final_dir / "Hospital_Contacts.csv"), trauma)

    # Consistency guards (fail loudly rather than write a bad table).
    for lead in leads:
        assert lead["current_operational_status"] == STATUS_UNKNOWN
        assert lead["verification_status"] == VERIFICATION_DEFAULT and not lead["verbatim_quote"]
        assert lead["capability_code"] in codes or lead["capability_code"] == UNMAPPED_CODE
        if lead["identity_status"] != IDENTITY_MATCHED:
            assert lead["release_hospital_id"] == ""

    out = args.out_dir
    write_csv(out / "kb_leads.csv", LEAD_COLUMNS, leads)
    write_csv(out / "kb_coordinates_clean.csv", list(coords[0].keys()), coords)
    write_csv(out / "kb_contacts_clean.csv", list(contacts[0].keys()), contacts)
    sample = sample_leads(leads, args.sample_size, args.seed)
    write_csv(out / "kb_verification_sample.csv", ["lead_id", "source_url", "source_locator", "claim_text", "quantity", "unit"],
              [{k: s[k] for k in ("lead_id", "source_url", "source_locator", "claim_text", "quantity", "unit")} for s in sample])

    identity = {}
    for status in (IDENTITY_MATCHED, IDENTITY_AMBIGUOUS, IDENTITY_UNMATCHED):
        rows = [l for l in leads if l["identity_status"] == status]
        identity[status] = (len(rows), len({l["kb_hospital_id"] for l in rows}))
    by_raw: dict[str, tuple[int, str]] = {}
    for raw, count in Counter(l["raw_capability_code"] for l in leads).most_common():
        resolution = next(l["code_resolution"] for l in leads if l["raw_capability_code"] == raw)
        by_raw[raw] = (count, resolution)
    mapped = sum(1 for l in leads if l["capability_code"] != UNMAPPED_CODE)
    verification_path = out / "kb_verification_results.json"
    verification_note = "No verification results recorded."
    if verification_path.exists():
        verification_note = json.loads(verification_path.read_text(encoding="utf-8")).get("summary", verification_note)

    steps = [
        {"step": "1. Read packs (final, partial)", "before": f"{pack_stats['final_rows']} + {pack_stats['partial_rows']}",
         "after": pack_stats["rows_after_pack_merge"], "note": f"{pack_stats['partial_rows_already_in_final']} partial rows already in final; {pack_stats['partial_only_rows_added']} new"},
        {"step": "2. Collapse exact duplicate claims", "before": lead_stats["evidence_rows_in"], "after": lead_stats["leads_out"],
         "note": "same hospital, source, raw code, claim, quantity and unit; evidence ids kept"},
        {"step": "3. Identity via release_link + name + district", "before": lead_stats["leads_out"],
         "after": identity[IDENTITY_MATCHED][0], "note": f"matched_high leads; ambiguous {identity[IDENTITY_AMBIGUOUS][0]}, unmatched {identity[IDENTITY_UNMATCHED][0]}"},
        {"step": "4. Capability code resolution", "before": lead_stats["leads_out"], "after": mapped,
         "note": f"mapped to catalogue; {lead_stats['leads_out'] - mapped} unmapped_code"},
    ]
    report = {
        "steps": steps,
        "identity": identity,
        "identity_basis": dict(Counter(l["identity_basis"] for l in leads).most_common()),
        "codes": {"mapped": mapped, "unmapped": len(leads) - mapped, "by_raw": by_raw},
        "district_how": dict(Counter(clean_district(l["district_raw"], district_canon)[1] for l in leads)),
        "coordinate_flags": coord_flags,
        "phones": sum(1 for c in contacts if c["phone_digits"]),
        "verification_note": verification_note,
        "blockers": [
            f"Capability codes not in config/v2 for {len(leads) - mapped} leads; config owner must decide aliases (e.g. ct_scanner, mri_scanner, portable_xray).",
            f"Ambiguous identity for {identity[IDENTITY_AMBIGUOUS][1]} KB hospitals; not mapped to release.",
            f"Unmatched identity for {identity[IDENTITY_UNMATCHED][1]} KB hospitals (TAEI-only or no release link).",
            "data/statewide/staging/ is not in .gitignore (only data/statewide/enriched/ is); add it before any staging file is created in a tracked tree.",
            f"Release dataset version of overlay: {release_version}.",
        ],
    }
    write_report(out / "kb_quality_report.md", report)
    print(json.dumps({"leads": len(leads), "identity": identity, "mapped": mapped, "unmapped": len(leads) - mapped,
                      "coordinate_flags": coord_flags, "pack": pack_stats, "leads_stats": lead_stats}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
