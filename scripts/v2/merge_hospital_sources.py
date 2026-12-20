#!/usr/bin/env python3
"""Merge Tamil Nadu hospital sources into the Golden Hour statewide staging layer.

Reproducible and offline. Reads only local inputs:
  - data/out/golden-v2.db              (release, v2_hospital, 2,569 rows; read-only)
  - data/statewide/enriched/Tamil_Nadu_Trauma_Care_Hospitals_Enriched.csv (779 trauma rows)
  - data/statewide/staging/kb_*.csv    (knowledge-base leads, coordinates, contacts)
  - data/statewide/raw/bulk/*          (HF TN govt, NIC, HDX, Virtue Foundation)
  - data/statewide/raw/bulk/register.json (licence status per source)
  - data/raw/boundaries/tamil_nadu_admin1.geojson (scope polygon)

Writes (all local, git-ignored) under data/statewide/staging/:
  hospitals_canonical.csv, hospitals_public_projection.csv, source_records_normalised.csv,
  identity_map.csv, identity_review.csv, district_mapping.csv, merge_quality_report.md,
  merge_quality_summary.json
and a tracked summary (counts only, no row data) at docs/v2/merge_quality_report.md.

Rules enforced here:
  - No capability is promoted: every capability claim is written as unverified_lead.
  - Current operational status is always unknown.
  - Coordinates are source-listed, never verified.
  - A field whose source licence is not public-eligible never reaches the public projection.
  - Missing values stay unknown (empty), never zero.

Run:  .venv/Scripts/python.exe scripts/v2/merge_hospital_sources.py
"""

from __future__ import annotations

import csv
import json
import math
import re
import sqlite3
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

from shapely.geometry import Point, shape
from shapely.prepared import prep

ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "data/out/golden-v2.db"
TRAUMA_CSV = ROOT / "data/statewide/enriched/Tamil_Nadu_Trauma_Care_Hospitals_Enriched.csv"
STAGING = ROOT / "data/statewide/staging"
BULK = ROOT / "data/statewide/raw/bulk"
REGISTER = BULK / "register.json"
BOUNDARY = ROOT / "data/raw/boundaries/tamil_nadu_admin1.geojson"
DOC_SUMMARY = ROOT / "docs/v2/merge_quality_report.md"

SRC = {
    "hf": BULK / "hf_tn_govt_facilities/tamil_nadu_nhm_facilities.csv",
    "nic": BULK / "nic_india_health_facilities/INDIA_HEALTH_FACILITIES_NIC.geojson",
    "hdx": BULK / "hdx_ind_health_facilities/hotosm_ind_health_facilities_osm_geojson.zip",
    "vf": BULK / "virtue_foundation/VF_Hackathon_Dataset_India_Large.xlsx",
}
KB_LEADS = STAGING / "kb_leads.csv"
KB_COORDS = STAGING / "kb_coordinates_clean.csv"
KB_CONTACTS = STAGING / "kb_contacts_clean.csv"

MATCH_RADIUS_M = 500.0
NAME_THRESHOLD = 0.88
PUBLIC_LICENCES = {"open_licence_verified", "attribution_share_alike"}
RESTRICTED = "permission_required_unresolved"

# Provenance groups. Coordinates and designations count as agreement only across different groups.
# release, NK48 trauma directory and KB coordinates all derive from the NK48 directory: one group.
GROUP_OF = {
    "release": "nk48_directory",
    "nk48": "nk48_directory",
    "kb_coord": "nk48_directory",
    "taei": "taei_directory",
    "kb_pack": "kb_pack",
    "hf": "hf_tn_govt",
    "nic": "nic_healthgis",
    "hdx": "hdx_osm",
    "vf": "vf_hackathon",
}
GROUP_RANK = {
    "nk48_directory": 0,
    "hf_tn_govt": 1,
    "nic_healthgis": 2,
    "hdx_osm": 3,
    "vf_hackathon": 4,
    "taei_directory": 5,
    "kb_pack": 6,
}
REGISTER_ID = {
    "hf": "hf_tn_govt_health_facilities",
    "nic": "nic_india_health_facilities",
    "hdx": "hdx_ind_health_facilities_osm",
    "vf": "vf_hackathon_india_large",
}

# The 38 official Tamil Nadu districts (spelling as held in the release).
DISTRICTS_38 = [
    "Ariyalur",
    "Chengalpattu",
    "Chennai",
    "Coimbatore",
    "Cuddalore",
    "Dharmapuri",
    "Dindigul",
    "Erode",
    "Kallakurichi",
    "Kancheepuram",
    "Kanyakumari",
    "Karur",
    "Krishnagiri",
    "Madurai",
    "Mayiladuthurai",
    "Nagapattinam",
    "Namakkal",
    "Perambalur",
    "Pudukkottai",
    "Ramanathapuram",
    "Ranipet",
    "Salem",
    "Sivaganga",
    "Tenkasi",
    "Thanjavur",
    "The Nilgiris",
    "Theni",
    "Thoothukudi",
    "Tiruchirappalli",
    "Tirunelveli",
    "Tirupathur",
    "Tiruppur",
    "Tiruvallur",
    "Tiruvannamalai",
    "Tiruvarur",
    "Vellore",
    "Villupuram",
    "Virudhunagar",
]
# Spelling variants seen in the source files, mapped to the official name.
DISTRICT_VARIANTS = {
    "Viluppuram": "Villupuram",
    "Kanchipuram": "Kancheepuram",
    "Nilgiri": "The Nilgiris",
    "Nilgiris": "The Nilgiris",
    "Tiruchchirappli": "Tiruchirappalli",
    "Tiruchirapalli": "Tiruchirappalli",
    "Trichy": "Tiruchirappalli",
    "Tiruvannamala": "Tiruvannamalai",
    "Thiruvannamalai": "Tiruvannamalai",
    "Pudukotai": "Pudukkottai",
    "Pudukkotai": "Pudukkottai",
    "Nagapattinum": "Nagapattinam",
    "Triunelveli": "Tirunelveli",
    "Trivallur": "Tiruvallur",
    "Thiruvallur": "Tiruvallur",
    "Namakal": "Namakkal",
    "Tuticorin": "Thoothukudi",
    "Thoothukkudi": "Thoothukudi",
    "Thiruvarur": "Tiruvarur",
    "Dharampuri": "Dharmapuri",
    "Peramballur": "Perambalur",
    "Kaniyakumari": "Kanyakumari",
    "Teni": "Theni",
    "Tirupattur": "Tirupathur",
    "Tirupathur": "Tirupathur",
    "Chengalpet": "Chengalpattu",
    "Kallakkurichi": "Kallakurichi",
    "Tiruppur": "Tiruppur",
    "Tirupur": "Tiruppur",
    "Mayiladuturai": "Mayiladuthurai",
    "Sivagangai": "Sivaganga",
    "Ramnad": "Ramanathapuram",
    "Thiruchirappalli": "Tiruchirappalli",
    "Tanjore": "Thanjavur",
    "Madras": "Chennai",
    "Kancheepuram": "Kancheepuram",
    "Kanniyakumari": "Kanyakumari",
    "Thiruvarur ": "Tiruvarur",
}
OUT_OF_STATE_DISTRICTS = {"Puducherry", "Karaikal", "Mahe", "Yanam"}

# Generic words removed from names before comparison (matching only; display names keep them).
STOP = {
    "hospital",
    "hospitals",
    "hosp",
    "govt",
    "government",
    "gh",
    "medical",
    "college",
    "pvt",
    "private",
    "ltd",
    "limited",
    "tn",
    "tamil",
    "nadu",
    "the",
    "and",
    "of",
    "centre",
    "center",
    "clinic",
    "phc",
    "chc",
    "uphc",
    "hsc",
    "sub",
    "district",
    "taluk",
    "dispensary",
    "institute",
    "multi",
    "speciality",
    "specialty",
    "super",
    "nursing",
    "home",
    "for",
    "in",
    "at",
    "dr",
    "mr",
    "health",
    "care",
    "wellness",
}
NAME_PLACEHOLDERS = {
    "",
    "null",
    "none",
    "na",
    "nan",
    "n a",
    "unknown",
    "not available",
    "-",
    "--",
    "nil",
}
SOCIAL_DOMAINS = (
    "facebook.",
    "twitter.",
    "instagram.",
    "linkedin.",
    "justdial.",
    "practo.",
    "google.",
    "youtube.",
    "wa.me",
    "whatsapp.",
    "x.com",
    "sulekha.",
    "yellowpages.",
    "indiamart.",
)

STATS: dict[str, Counter] = defaultdict(Counter)


def bump(source: str, key: str, n: int = 1) -> None:
    STATS[source][key] += n


# --------------------------------------------------------------------------- text helpers


def normalise_text(s: str | None) -> str:
    """Unicode-normalise, strip accents, lower-case, replace punctuation. Used for keys only."""
    if s is None:
        return ""
    s = unicodedata.normalize("NFKD", str(s))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.lower().replace("&", " and ")
    s = re.sub(r"[^0-9a-z]+", " ", s)
    return " ".join(s.split())


def is_placeholder(raw: str | None) -> bool:
    if raw is None:
        return True
    return normalise_text(raw) in NAME_PLACEHOLDERS or str(raw).strip() == ""


def clean_display_name(raw: str | None) -> str | None:
    """Display name: NFC, collapsed whitespace, trailing ', TN.' place suffix removed."""
    if is_placeholder(raw):
        return None
    s = unicodedata.normalize("NFC", str(raw)).strip()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\s*,\s*", ", ", s)
    s = re.sub(r"(,\s*)?\bTN\.?$", "", s, flags=re.IGNORECASE).strip(" ,.")
    return s or None


def name_core(raw: str | None) -> str:
    """Matching key: normalised tokens without generic suffix words (e.g. Hospital, Govt, Medical College)."""
    base = normalise_text(raw)
    toks = [t for t in base.split() if t not in STOP]
    if not toks:
        toks = base.split()
    return " ".join(toks)


def name_head(raw: str | None) -> str:
    """Facility head: the text before the first comma (drops ', Place TN.' suffixes), as a matching key."""
    if raw is None:
        return ""
    text = str(raw)
    return name_core(text.split(",")[0]) if "," in text else name_core(text)


def name_similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    # Single-letter initials (e.g. "M.R." vs "M.M.") must agree exactly.
    if sorted(t for t in a.split() if len(t) == 1) != sorted(t for t in b.split() if len(t) == 1):
        return 0.0
    r1 = SequenceMatcher(None, a, b).ratio()
    r2 = SequenceMatcher(None, " ".join(sorted(a.split())), " ".join(sorted(b.split()))).ratio()
    return max(r1, r2)


def key_of(raw: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", normalise_text(raw))


# --------------------------------------------------------------------------- districts


def build_district_index() -> dict[str, str]:
    idx = {key_of(d): d for d in DISTRICTS_38}
    for variant, canon in DISTRICT_VARIANTS.items():
        idx.setdefault(key_of(variant), canon)
    return idx


DISTRICT_INDEX = build_district_index()
DISTRICT_MAP_ROWS: list[dict] = []


def map_district(raw: str | None, source: str) -> tuple[str | None, str]:
    """Map a source district to one of the 38 official districts. Returns (district, how)."""
    if is_placeholder(raw):
        bump(source, "district_missing")
        return None, "missing"
    k = key_of(raw)
    if k in DISTRICT_INDEX:
        canon = DISTRICT_INDEX[k]
        how = "exact" if str(raw).strip() == canon else "variant"
        bump(source, f"district_{how}")
        DISTRICT_MAP_ROWS.append(
            {"source": source, "raw": str(raw).strip(), "canonical": canon, "how": how}
        )
        return canon, how
    if k in {key_of(x) for x in OUT_OF_STATE_DISTRICTS}:
        bump(source, "district_outside_tamil_nadu")
        return None, "outside_tamil_nadu"
    bump(source, "district_unmapped")
    DISTRICT_MAP_ROWS.append(
        {"source": source, "raw": str(raw).strip(), "canonical": "", "how": "unmapped"}
    )
    return None, "unmapped"


# --------------------------------------------------------------------------- coordinates

_BOUNDARY_GEOM = None
_BOUNDARY_UNION = None


def tn_geometry_union():
    global _BOUNDARY_UNION
    if _BOUNDARY_UNION is None:
        doc = json.loads(BOUNDARY.read_text(encoding="utf-8"))
        geoms = [shape(f["geometry"]) for f in doc["features"]]
        union = geoms[0]
        for g in geoms[1:]:
            union = union.union(g)
        _BOUNDARY_UNION = union
    return _BOUNDARY_UNION


def tn_geometry():
    global _BOUNDARY_GEOM
    if _BOUNDARY_GEOM is None:
        _BOUNDARY_GEOM = prep(tn_geometry_union())
    return _BOUNDARY_GEOM


def in_tamil_nadu(lat: float, lon: float) -> bool:
    return tn_geometry().covers(Point(lon, lat))


def haversine_m(a_lat: float, a_lon: float, b_lat: float, b_lon: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(a_lat), math.radians(b_lat)
    dp = p2 - p1
    dl = math.radians(b_lon - a_lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(h)))


def check_coord(lat_raw, lon_raw, source: str) -> dict:
    """Validate a coordinate pair. Returns dict(lat, lon, flags, usable)."""
    flags: list[str] = []
    if is_placeholder(None if lat_raw is None else str(lat_raw)) or is_placeholder(
        None if lon_raw is None else str(lon_raw)
    ):
        bump(source, "coord_missing")
        return {"lat": None, "lon": None, "flags": ["coordinate_missing"], "usable": False}
    try:
        lat, lon = float(str(lat_raw).strip()), float(str(lon_raw).strip())
    except ValueError:
        bump(source, "coord_unparseable")
        return {"lat": None, "lon": None, "flags": ["coordinate_unparseable"], "usable": False}
    if (
        not (math.isfinite(lat) and math.isfinite(lon))
        or not (-90 <= lat <= 90)
        or not (-180 <= lon <= 180)
        or (lat == 0 and lon == 0)
    ):
        bump(source, "coord_invalid")
        return {"lat": None, "lon": None, "flags": ["coordinate_invalid"], "usable": False}
    if not in_tamil_nadu(lat, lon):
        bump(source, "coord_outside_tamil_nadu")
        if 76 <= lat <= 81 and 8 <= lon <= 14:
            flags.append("possible_swapped_lat_lon")
        # Distance to the state boundary (metres, approximate) to separate border/coast cases.
        dist_m = tn_geometry_union().distance(Point(lon, lat)) * 111000.0
        if dist_m < 1000:
            flags.append("outside_tamil_nadu_within_1km_of_border")
            bump(source, "coord_outside_within_1km_of_border")
        return {"lat": lat, "lon": lon, "flags": ["outside_tamil_nadu"] + flags, "usable": False}
    bump(source, "coord_valid_in_tamil_nadu")
    return {"lat": lat, "lon": lon, "flags": flags, "usable": True}


# --------------------------------------------------------------------------- phones and websites


def split_list_field(raw) -> list[str]:
    """Accepts a JSON list string, a delimited string, or None."""
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(x) for x in raw]
    text = str(raw).strip()
    if text.startswith("["):
        try:
            v = json.loads(text)
            if isinstance(v, list):
                return [str(x) for x in v]
        except json.JSONDecodeError:
            pass
    return [t for t in re.split(r"[,;/|\n]", text) if t.strip()]


def clean_phone(token: str, source: str, label: str) -> dict | None:
    """Return {e164, national, flags, label, verified} or None for placeholder/unusable tokens."""
    t = token.strip()
    digits = re.sub(r"\D", "", t)
    if normalise_text(t) in NAME_PLACEHOLDERS or not digits or set(digits) == {"0"}:
        bump(source, "phone_placeholder")
        return None
    flags: list[str] = []
    national = digits
    if len(digits) == 12 and digits.startswith("91"):
        national = digits[2:]
        flags.append("stripped_+91")
    elif len(digits) == 11 and digits.startswith("0"):
        national = digits[1:]
        flags.append("stripped_trunk_0")
    if len(national) == 10:
        e164 = "+91" + national
    elif 8 <= len(national) <= 9:
        e164 = None
        flags.append("incomplete_number")
        bump(source, "phone_incomplete")
    else:
        bump(source, "phone_implausible")
        return None
    bump(source, "phone_valid_format" if e164 else "phone_kept_unparsed")
    return {"e164": e164, "national": national, "flags": flags, "label": label, "verified": False}


def clean_websites(raw_list: list[str], source: str) -> list[str]:
    out = []
    for w in raw_list:
        w = w.strip()
        if is_placeholder(w):
            bump(source, "website_placeholder")
            continue
        low = w.lower()
        if any(d in low for d in SOCIAL_DOMAINS):
            bump(source, "website_social_or_directory_excluded")
            continue
        if not low.startswith(("http://", "https://")):
            w = "https://" + w
        out.append(w)
    return sorted(set(out))


# --------------------------------------------------------------------------- record model


def new_record(source: str, raw_id: str, **kw) -> dict:
    rec = {
        "sid": f"{source}:{raw_id}",
        "source": source,
        "group": GROUP_OF[source],
        "raw_id": raw_id,
        "name_raw": None,
        "name_clean": None,
        "core": "",
        "head": "",
        "district_raw": None,
        "district": None,
        "district_how": "",
        "lat": None,
        "lon": None,
        "coord_flags": [],
        "usable": False,
        "phones": [],
        "websites": [],
        "ownership_hint": None,
        "facility_hint": None,
        "claims": [],
        "nk48_listed": None,
        "taei_listed": None,
        "licence": RESTRICTED,
        "in_scope": False,
        "scope_note": "",
        "identity": "",
        "identity_reason": "",
        "matched_release": None,
        "match_basis": "",
        "match_score": None,
        "review_candidates": "",
    }
    rec.update(kw)
    return rec


def finish_record(rec: dict, source: str) -> dict:
    """Attach matching heads and set scope (in_scope = Tamil Nadu evidence from district or coordinate)."""
    rec["head"] = name_head(rec.get("name_raw"))
    if rec["usable"]:
        rec["in_scope"] = True
    elif rec["district"]:
        rec["in_scope"] = True
        rec["scope_note"] = "district_in_tamil_nadu_no_usable_coordinate"
    else:
        rec["scope_note"] = "out_of_scope_or_no_tamil_nadu_evidence"
    if rec["district"] is None and rec["usable"]:
        rec["scope_note"] = "coordinate_in_tamil_nadu_district_unknown"
        rec["in_scope"] = True
    if rec["in_scope"]:
        bump(source, "in_scope")
    return rec


# --------------------------------------------------------------------------- loaders


def load_licences() -> dict[str, str]:
    reg = json.loads(REGISTER.read_text(encoding="utf-8"))
    by_id = {e["id"]: e["licence_status"] for e in reg["entries"]}
    out = {}
    for key, rid in REGISTER_ID.items():
        out[GROUP_OF[key]] = by_id.get(rid, RESTRICTED)
    out["nk48_directory"] = RESTRICTED  # Source_Registry: permission_unresolved_local_only
    out["taei_directory"] = RESTRICTED
    out["kb_pack"] = RESTRICTED  # knowledge-base pack, no licence statement recorded
    return out


def load_release(con: sqlite3.Connection) -> dict[str, dict]:
    ext: dict[str, dict] = defaultdict(dict)
    for hid, ns, val in con.execute(
        "select hospital_id, namespace, value from v2_external_id "
        "where namespace in ('nk48_row_id', 'cmchis_entity_code')"
    ):
        ext[hid][ns] = val
    out = {}
    con.row_factory = sqlite3.Row
    for r in con.execute("select * from v2_hospital order by hospital_id"):
        hid = r["hospital_id"]
        bump("release", "rows")
        name_clean = clean_display_name(r["name_en"])
        if name_clean is None:
            bump("release", "name_placeholder")
        district, how = map_district(r["district"], "release")
        coord = check_coord(r["lat"], r["lon"], "release")
        rec = new_record(
            "release",
            hid,
            name_raw=r["name_en"],
            name_clean=name_clean,
            core=name_core(r["name_en"]),
            district_raw=r["district"],
            district=district,
            district_how=how,
            lat=coord["lat"],
            lon=coord["lon"],
            coord_flags=coord["flags"],
            usable=coord["usable"],
            ownership_hint=None if r["ownership"] in (None, "unknown") else r["ownership"],
            facility_hint=None if r["facility_type"] in (None, "unknown") else r["facility_type"],
            licence=GROUP_LICENCE["nk48_directory"],
        )
        rec["nk48_row_id"] = ext[hid].get("nk48_row_id")
        rec["cmchis_entity_code"] = ext[hid].get("cmchis_entity_code")
        rec["ownership_release"] = r["ownership"]
        rec["facility_release"] = r["facility_type"]
        rec["operational_status_release"] = r["operational_status"]
        if coord["usable"]:
            bump("release", "coords_usable")
        out[hid] = finish_record(rec, "release")
    con.row_factory = None
    return out


def load_trauma() -> list[dict]:
    out = []
    with TRAUMA_CSV.open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            bump("nk48", "rows")
            hid = r["hospital_id"]
            name_clean = clean_display_name(r["hospital_name"])
            if name_clean is None:
                bump("nk48", "name_placeholder")
            district, how = map_district(r["district"], "nk48")
            coord = check_coord(r["latitude"], r["longitude"], "nk48")
            rec = new_record(
                "nk48",
                hid,
                name_raw=r["hospital_name"],
                name_clean=name_clean,
                core=name_core(r["hospital_name"]),
                district_raw=r["district"],
                district=district,
                district_how=how,
                lat=coord["lat"],
                lon=coord["lon"],
                coord_flags=coord["flags"],
                usable=coord["usable"],
                ownership_hint=r["ownership"] if r["ownership"] not in ("", "unknown") else None,
                facility_hint=r["facility_type"] or None,
                licence=GROUP_LICENCE["nk48_directory"],
            )
            rec["nk48_listed"] = r["nk48_listed"] == "listed"
            rec["taei_listed"] = r["taei_listed"] == "listed"
            rec["nk48_source_row"] = r["nk48_source_row"]
            rec["nk48_entity_code"] = r["nk48_entity_code"]
            rec["nk48_status_raw"] = r["nk48_listed"]
            rec["taei_status_raw"] = r["taei_listed"]
            if r["emergency_phone"].strip():
                for tok in split_list_field(r["emergency_phone"]):
                    p = clean_phone(tok, "nk48", "nk48_directory:emergency_phone")
                    if p:
                        rec["phones"].append(p)
            else:
                bump("nk48", "phone_empty")
            if r["operational_status"] != "unknown":
                bump("nk48", "operational_status_not_unknown")
            out.append(finish_record(rec, "nk48"))
    return out


def load_kb() -> tuple[dict, dict, list[dict], dict]:
    coords: dict[str, dict] = {}
    with KB_COORDS.open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            bump("kb", "coord_rows")
            coord = check_coord(r["latitude"], r["longitude"], "kb")
            coords[r["kb_hospital_id"]] = {
                "lat": coord["lat"],
                "lon": coord["lon"],
                "flags": coord["flags"],
                "usable": coord["usable"],
                "release_id": r["release_hospital_id"],
                "source_id": r["source_id"],
            }
    contacts: dict[str, list[dict]] = defaultdict(list)
    with KB_CONTACTS.open(encoding="utf-8", newline="") as fh:
        for i, r in enumerate(csv.DictReader(fh), 1):
            bump("kb", "contact_rows")
            kid = r["kb_hospital_id"]
            if r["contact_type"].startswith("phone") or r["phone_digits"]:
                p = clean_phone(
                    r["phone_digits"] or r["value_raw"], "kb", f"kb_pack:{r['contact_type']}"
                )
                if p:
                    contacts[kid].append({"kind": "phone", "value": p})
            else:
                ws = clean_websites([r["value_clean"] or r["value_raw"]], "kb")
                for w in ws:
                    contacts[kid].append({"kind": "website", "value": w, "row": i})
    leads: dict[str, list[dict]] = defaultdict(list)
    with KB_LEADS.open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            bump("kb", "lead_rows")
            if r["verification_status"] != "unverified_lead":
                bump("kb", "lead_status_downgraded_to_unverified")
            if r["claim_polarity"] != "positive":
                bump("kb", "lead_negative_or_other")
                continue
            leads[r["kb_hospital_id"]].append(
                {
                    "lead_id": r["lead_id"],
                    "capability_code": r["capability_code"],
                    "release_id": r["release_hospital_id"],
                    "identity_status": r["identity_status"],
                    "source_id": r["source_id"],
                }
            )
    return coords, contacts, leads, {}


def _vf_xlsx_rows(path: Path) -> list[list]:
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(path) as z:
        ss = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall(ns + "si"):
                ss.append("".join(t.text or "" for t in si.iter(ns + "t")))
        root = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
    rows = []
    for r in root.iter(ns + "row"):
        vals: dict[int, str | None] = {}
        for c in r.findall(ns + "c"):
            ref = c.get("r")
            n = 0
            for ch in re.match(r"[A-Z]+", ref).group(0):
                n = n * 26 + ord(ch) - 64
            idx = n - 1
            t = c.get("t")
            v = c.find(ns + "v")
            if t == "s" and v is not None:
                val = ss[int(v.text)]
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(ns + "t"))
            else:
                val = v.text if v is not None else None
            vals[idx] = val
        mx = max(vals) if vals else -1
        rows.append([vals.get(i) for i in range(mx + 1)])
    return rows


def load_vf() -> list[dict]:
    rows = _vf_xlsx_rows(SRC["vf"])
    hdr = rows[0]
    col = {h: i for i, h in enumerate(hdr)}
    out = []

    def g(row, name):
        i = col[name]
        return row[i] if i < len(row) else None

    for n, row in enumerate(rows[1:], 1):
        bump("vf", "rows")
        state_raw = g(row, "address_stateOrRegion")
        sk = key_of(state_raw)
        if sk not in ("tamilnadu", "tn"):
            bump("vf", "state_not_tamil_nadu")
            continue
        if str(state_raw).strip() == "Tamil Nadu":
            bump("vf", "tn_state_exact_label")
        else:
            bump("vf", "tn_state_variant_label")
        bump("vf", "tn_rows")
        name_raw = g(row, "name")
        name_clean = clean_display_name(None if name_raw in (None, "null") else name_raw)
        if name_clean is None:
            bump("vf", "name_placeholder")
        city = g(row, "address_city")
        district, how = map_district(None if city in (None, "null") else city, "vf")
        if district is None and how in ("unmapped", "missing"):
            bump("vf", "city_not_a_district")
        coord = check_coord(g(row, "latitude"), g(row, "longitude"), "vf")
        rec = new_record(
            "vf",
            f"row{n:05d}",
            name_raw=name_raw if name_raw != "null" else None,
            name_clean=name_clean,
            core=name_core(name_raw),
            district_raw=city,
            district=district,
            district_how=how,
            lat=coord["lat"],
            lon=coord["lon"],
            coord_flags=coord["flags"],
            usable=coord["usable"],
            facility_hint=None
            if g(row, "facilityTypeId") in (None, "null")
            else g(row, "facilityTypeId"),
            licence=GROUP_LICENCE["vf_hackathon"],
        )
        phone_tokens = split_list_field(g(row, "phone_numbers")) + split_list_field(
            g(row, "officialPhone")
        )
        seen = set()
        for tok in phone_tokens:
            p = clean_phone(tok, "vf", "vf:phone_numbers/officialPhone")
            if p and p["national"] not in seen:
                seen.add(p["national"])
                rec["phones"].append(p)
        rec["websites"] = clean_websites(
            split_list_field(g(row, "websites")) + split_list_field(g(row, "officialWebsite")), "vf"
        )
        claims = []
        for field, label in (
            ("specialties", "specialty"),
            ("procedure", "procedure"),
            ("equipment", "equipment"),
            ("capability", "capability"),
        ):
            for item in split_list_field(g(row, field)):
                if not is_placeholder(item):
                    claims.append(f"{label}:{item.strip()}")
        rec["claims"] = claims
        if claims:
            bump("vf", "rows_with_unverified_claims")
        out.append(finish_record(rec, "vf"))
    return out


def load_hf() -> list[dict]:
    out = []
    with SRC["hf"].open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            bump("hf", "rows")
            raw_id = r["id"]
            name_clean = clean_display_name(r["facility_name"])
            if name_clean is None:
                bump("hf", "name_placeholder")
            district, how = map_district(r["district"], "hf")
            coord = check_coord(r["latitude"], r["longitude"], "hf")
            rec = new_record(
                "hf",
                raw_id,
                name_raw=r["facility_name"],
                name_clean=name_clean,
                core=name_core(r["facility_name"]),
                district_raw=r["district"],
                district=district,
                district_how=how,
                lat=coord["lat"],
                lon=coord["lon"],
                coord_flags=coord["flags"],
                usable=coord["usable"],
                ownership_hint="gov",
                facility_hint=r["facility_type"],
                licence=GROUP_LICENCE["hf_tn_govt"],
            )
            out.append(finish_record(rec, "hf"))
    return out


def load_nic() -> list[dict]:
    doc = json.loads(SRC["nic"].read_text(encoding="utf-8"))
    out = []
    for f in doc["features"]:
        p = f.get("properties") or {}
        if str(p.get("state", "")).upper().replace(" ", "") != "TAMILNADU":
            bump("nic", "feature_not_tamil_nadu")
            continue
        bump("nic", "rows")
        coords = (f.get("geometry") or {}).get("coordinates") or [None, None]
        raw_id = str(p.get("source_id"))
        name_clean = clean_display_name(p.get("name"))
        if name_clean is None:
            bump("nic", "name_placeholder")
        district, how = map_district(p.get("district"), "nic")
        coord = check_coord(coords[1], coords[0], "nic")
        rec = new_record(
            "nic",
            raw_id,
            name_raw=p.get("name"),
            name_clean=name_clean,
            core=name_core(p.get("name")),
            district_raw=p.get("district"),
            district=district,
            district_how=how,
            lat=coord["lat"],
            lon=coord["lon"],
            coord_flags=coord["flags"],
            usable=coord["usable"],
            ownership_hint="gov",
            facility_hint=p.get("layer"),
            licence=GROUP_LICENCE["nic_healthgis"],
        )
        out.append(finish_record(rec, "nic"))
    return out


def load_hdx() -> list[dict]:
    """HDX OSM health facilities: keep points inside the Tamil Nadu polygon only."""
    poly = tn_geometry()
    out = []
    with zipfile.ZipFile(SRC["hdx"]) as z:
        doc = json.loads(z.read("health_facilities.geojson"))
    for f in doc["features"]:
        bump("hdx", "rows_india")
        geom = f.get("geometry") or {}
        if geom.get("type") == "Point":
            lon, lat = geom["coordinates"][0], geom["coordinates"][1]
        else:
            s = shape(geom)
            lon, lat = s.representative_point().x, s.representative_point().y
        if not poly.covers(Point(lon, lat)):
            continue
        bump("hdx", "rows_in_tamil_nadu_polygon")
        p = f.get("properties") or {}
        name_raw = p.get("name_en") or p.get("name")
        name_clean = clean_display_name(name_raw)
        if name_clean is None:
            bump("hdx", "name_placeholder")
        district, how = map_district(p.get("adm2_name"), "hdx")
        coord = check_coord(lat, lon, "hdx")
        raw_id = str(p.get("id"))
        rec = new_record(
            "hdx",
            raw_id,
            name_raw=name_raw,
            name_clean=name_clean,
            core=name_core(name_raw),
            district_raw=p.get("adm2_name"),
            district=district,
            district_how=how,
            lat=coord["lat"],
            lon=coord["lon"],
            coord_flags=coord["flags"],
            usable=coord["usable"],
            facility_hint=p.get("healthcare") or p.get("amenity"),
            licence=GROUP_LICENCE["hdx_osm"],
        )
        out.append(finish_record(rec, "hdx"))
    return out


GROUP_LICENCE: dict[str, str] = {}


# --------------------------------------------------------------------------- identity


def build_release_token_index(releases: dict[str, dict]) -> dict[str, set]:
    idx: dict[str, set] = defaultdict(set)
    for rid, r in releases.items():
        for t in set(r["core"].split()) | set(r["head"].split()):
            idx[t].add(rid)
    return idx


def place_only_core(core: str, district: str | None) -> bool:
    """True when every remaining name token is (spelling-tolerantly) the district name: no facility word left."""
    if not core or not district:
        return False
    dtoks = normalise_text(district).split()
    return all(
        any(SequenceMatcher(None, t, d).ratio() >= 0.85 for d in dtoks) for t in core.split()
    )


def fuzzy_identity(rec: dict, releases: dict[str, dict], tok_idx: dict[str, set]) -> dict:
    """Name + district + (coordinates when both exist, under 500 m). Two or more passing candidates -> review."""
    if not rec["core"]:
        return {"status": "unmatched", "reason": "no_usable_name"}
    cand = set()
    for t in set(rec["core"].split()) | set(rec["head"].split()):
        cand |= tok_idx.get(t, set())
    scored = []
    for rid in cand:
        r = releases[rid]
        s = max(name_similarity(rec["core"], r["core"]), name_similarity(rec["head"], r["head"]))
        if s >= NAME_THRESHOLD:
            scored.append((rid, s))
    passing = []
    for rid, s in scored:
        r = releases[rid]
        if not rec["district"] or r["district"] != rec["district"]:
            continue
        dist = None
        if rec["usable"] and r["usable"]:
            dist = haversine_m(rec["lat"], rec["lon"], r["lat"], r["lon"])
            if dist > MATCH_RADIUS_M:
                continue
        passing.append((rid, s, dist))
    # A name that reduces to the place name alone (e.g. "Sivagangai PHC") is too generic for a high match.
    if passing and (
        place_only_core(rec["core"], rec["district"])
        or place_only_core(releases[passing[0][0]]["core"], releases[passing[0][0]]["district"])
    ):
        return {"status": "review", "reason": "generic_place_name_only", "cands": passing}
    if len(passing) == 1:
        rid, s, dist = passing[0]
        basis = (
            "name+district+coords_lt_500m"
            if dist is not None
            else "name+district (no coordinate pair to compare)"
        )
        return {
            "status": "matched_high",
            "rid": rid,
            "score": round(s, 3),
            "basis": basis,
            "dist": dist,
        }
    if len(passing) >= 2:
        return {"status": "review", "reason": "multiple_candidates", "cands": passing}
    if scored:
        reason = (
            "name_only_agreement_district_or_distance_failed"
            if rec["district"]
            else "name_only_agreement_district_unknown"
        )
        return {
            "status": "review",
            "reason": reason,
            "cands": [(rid, s, None) for rid, s in scored],
        }
    return {"status": "unmatched", "reason": "no_name_candidate_in_release"}


def describe_candidates(releases: dict[str, dict], cands) -> tuple[str, str]:
    ids, notes = [], []
    for rid, s, dist in cands:
        ids.append(rid)
        r = releases[rid]
        notes.append(
            f"{rid}|{r['district'] or ''}|{r['name_clean'] or ''}|sim={s:.2f}|"
            f"dist_m={'' if dist is None else round(dist)}"
        )
    return ";".join(ids), " || ".join(notes)


def record_duplicates(source: str, recs: list[dict]) -> None:
    """Flag duplicates within a source (flagged, never dropped)."""
    coord_seen: Counter = Counter()
    name_seen: Counter = Counter()
    for r in recs:
        if r["usable"]:
            coord_seen[(round(r["lat"], 5), round(r["lon"], 5))] += 1
        if r["core"] and r["district"]:
            name_seen[(r["core"], r["district"])] += 1
    bump(source, "dup_coordinate_records", sum(v for v in coord_seen.values() if v > 1))
    bump(source, "dup_name_district_records", sum(v for v in name_seen.values() if v > 1))
    for r in recs:
        if r["usable"] and coord_seen[(round(r["lat"], 5), round(r["lon"], 5))] > 1:
            r["coord_flags"] = list(r["coord_flags"]) + ["duplicate_coordinate_within_source"]
        if r["core"] and r["district"] and name_seen[(r["core"], r["district"])] > 1:
            r["coord_flags"] = list(r["coord_flags"]) + ["duplicate_name_district_within_source"]


def run_identity(releases: dict[str, dict], trauma: list[dict], others: list[dict]) -> dict:
    tok_idx = build_release_token_index(releases)
    key_map: dict[str, str] = {}
    for rid, r in releases.items():
        if r.get("nk48_row_id"):
            key_map[r["nk48_row_id"]] = rid
    counts = {
        "key_rows": 0,
        "key_district_disagree": 0,
        "key_no_release": 0,
        "entity_code_consistent": 0,
        "entity_code_inconsistent": 0,
    }
    # Trauma directory rows: key first (NK48 source row), fuzzy fallback.
    for t in trauma:
        src_row = t.get("nk48_source_row") or ""
        rid = key_map.get(src_row) if src_row else None
        if rid:
            counts["key_rows"] += 1
            r = releases[rid]
            ent = t.get("nk48_entity_code") or ""
            rel_ent = r.get("cmchis_entity_code") or ""
            if ent and rel_ent and ent.replace("H_", "") == rel_ent.replace("H_", ""):
                counts["entity_code_consistent"] += 1
            elif ent and rel_ent:
                counts["entity_code_inconsistent"] += 1
            if t["district"] and r["district"] and t["district"] != r["district"]:
                counts["key_district_disagree"] += 1
                t["identity"], t["identity_reason"] = "review", "key_district_disagree"
                t["review_candidates"] = f"{rid}|{r['district']}|{r['name_clean'] or ''}"
                t["matched_release"] = None
                t["_key_rid"] = rid
            else:
                t["identity"], t["match_basis"] = (
                    "matched_high",
                    "nk48_row_key" + ("+district" if t["district"] else ""),
                )
                t["matched_release"] = rid
                t["match_score"] = round(name_similarity(t["core"], r["core"]), 3)
        else:
            counts["key_no_release"] += 1
            res = fuzzy_identity(t, releases, tok_idx)
            apply_result(t, res, releases)
    # Other sources: fuzzy identity.
    for rec in others:
        if not rec["in_scope"]:
            rec["identity"], rec["identity_reason"] = "unmatched", "out_of_scope"
            continue
        res = fuzzy_identity(rec, releases, tok_idx)
        apply_result(rec, res, releases)
    # Shared-target flag (two source records resolving to the same release hospital).
    tgt = Counter(
        r["matched_release"] for r in trauma + others if r.get("identity") == "matched_high"
    )
    counts["shared_release_targets"] = sum(1 for k, v in tgt.items() if v > 1)
    return counts


def apply_result(rec: dict, res: dict, releases: dict[str, dict]) -> None:
    if res["status"] == "matched_high":
        rec["identity"] = "matched_high"
        rec["matched_release"] = res["rid"]
        rec["match_basis"] = res["basis"]
        rec["match_score"] = res["score"]
    elif res["status"] == "review":
        rec["identity"] = "review"
        rec["identity_reason"] = res["reason"]
        ids, notes = describe_candidates(releases, res["cands"])
        rec["review_candidates"] = ids
        rec["review_notes"] = notes
    else:
        rec["identity"] = "unmatched"
        rec["identity_reason"] = res["reason"]


# --------------------------------------------------------------------------- canonical build


def pick_coordinate(cands: list[dict]) -> tuple[dict | None, str, list[dict], str]:
    """cands: dicts with lat, lon, group, sid, licence. Returns (preferred, status, members, flag)."""
    valid = [c for c in cands if c["lat"] is not None]
    if not valid:
        return None, "unknown", [], ""
    best = None
    for a in valid:
        members = [
            b
            for b in valid
            if haversine_m(a["lat"], a["lon"], b["lat"], b["lon"]) <= MATCH_RADIUS_M
        ]
        groups = {b["group"] for b in members}
        key = (len(groups), len(members))
        if best is None or key > best[0]:
            best = (key, members)
    members = best[1]
    pref = min(members, key=lambda c: (GROUP_RANK.get(c["group"], 9), c["sid"]))
    groups = {c["group"] for c in members}
    conflict = ""
    for a in valid:
        for b in valid:
            if (
                a["group"] != b["group"]
                and haversine_m(a["lat"], a["lon"], b["lat"], b["lon"]) > MATCH_RADIUS_M
            ):
                conflict = "coordinate_conflict_gt_500m"
    status = "agreed_multi_source" if len(groups) >= 2 else "single_source"
    return pref, status, members, conflict


def most_restrictive(licences: list[str]) -> str:
    if not licences:
        return "not_applicable"
    if any(x not in PUBLIC_LICENCES for x in licences):
        return RESTRICTED
    return (
        "attribution_share_alike"
        if "attribution_share_alike" in licences
        else "open_licence_verified"
    )


def build_canonical(
    releases: dict[str, dict],
    trauma: list[dict],
    others: list[dict],
    kb_coords: dict,
    kb_contacts: dict,
    kb_leads: dict,
) -> list[dict]:
    t_by_rid: dict[str, list[dict]] = defaultdict(list)
    for t in trauma:
        if t.get("matched_release"):
            t_by_rid[t["matched_release"]].append(t)
    o_by_rid: dict[str, list[dict]] = defaultdict(list)
    for o in others:
        if o.get("identity") == "matched_high":
            o_by_rid[o["matched_release"]].append(o)
    rows = []
    for rid in sorted(releases):
        R = releases[rid]
        tr = t_by_rid.get(rid, [])
        ot = o_by_rid.get(rid, [])
        kb_ids = [t["raw_id"] for t in tr]
        # --- name
        name_c = []
        if R["name_clean"]:
            name_c.append(
                ("name", R["name_clean"], R["sid"], "release", R["licence"], "documented_listed")
            )
        for t in tr:
            if t["name_clean"]:
                name_c.append(
                    ("name", t["name_clean"], t["sid"], "nk48", t["licence"], "documented_listed")
                )
        for o in ot:
            if o["name_clean"]:
                name_c.append(
                    (
                        "name",
                        o["name_clean"],
                        o["sid"],
                        o["source"],
                        o["licence"],
                        "source_listed_unverified",
                    )
                )
        # --- district
        dist_vals = (
            [(R["district"], R["sid"], R["licence"], "documented_listed")] if R["district"] else []
        )
        for t in tr:
            if t["district"]:
                dist_vals.append((t["district"], t["sid"], t["licence"], "documented_listed"))
        for o in ot:
            if o["district"]:
                dist_vals.append(
                    (o["district"], o["sid"], o["licence"], "source_listed_unverified")
                )
        # --- ownership / facility hints
        own_vals = []
        if R.get("ownership_release"):
            own_vals.append((R["ownership_release"], R["sid"], R["licence"], "documented_listed"))
        for o in ot:
            if o.get("ownership_hint") and o["ownership_hint"] != "unknown":
                own_vals.append(
                    (o["ownership_hint"], o["sid"], o["licence"], "source_listed_unverified")
                )
        # --- coordinates
        coord_c = []
        if R["usable"]:
            coord_c.append(
                {
                    "lat": R["lat"],
                    "lon": R["lon"],
                    "group": R["group"],
                    "sid": R["sid"],
                    "licence": R["licence"],
                }
            )
        for t in tr:
            if t["usable"]:
                coord_c.append(
                    {
                        "lat": t["lat"],
                        "lon": t["lon"],
                        "group": t["group"],
                        "sid": t["sid"],
                        "licence": t["licence"],
                    }
                )
        for kid in kb_ids:
            kc = kb_coords.get(kid)
            if kc and kc["usable"]:
                coord_c.append(
                    {
                        "lat": kc["lat"],
                        "lon": kc["lon"],
                        "group": "nk48_directory",
                        "sid": f"kb_coord:{kid}",
                        "licence": RESTRICTED,
                    }
                )
        for o in ot:
            if o["usable"]:
                coord_c.append(
                    {
                        "lat": o["lat"],
                        "lon": o["lon"],
                        "group": o["group"],
                        "sid": o["sid"],
                        "licence": o["licence"],
                    }
                )
        pref, cstatus, members, cflag = pick_coordinate(coord_c)
        public_members = [m for m in members if m["licence"] in PUBLIC_LICENCES]
        public_coord = (
            min(public_members, key=lambda c: (GROUP_RANK.get(c["group"], 9), c["sid"]))
            if public_members
            else None
        )
        # --- phones and websites
        phone_c = []
        for ph in R.get("phones", []):
            phone_c.append((ph, R["sid"], R["licence"]))
        for t in tr:
            for ph in t["phones"]:
                phone_c.append((ph, t["sid"], t["licence"]))
        for o in ot:
            for ph in o["phones"]:
                phone_c.append((ph, o["sid"], o["licence"]))
        for kid in kb_ids:
            for item in kb_contacts.get(kid, []):
                if item["kind"] == "phone":
                    phone_c.append((item["value"], f"kb_contact:{kid}", RESTRICTED))
        web_c = []
        for o in ot:
            for w in o["websites"]:
                web_c.append((w, o["sid"], o["licence"]))
        for kid in kb_ids:
            for item in kb_contacts.get(kid, []):
                if item["kind"] == "website":
                    web_c.append((item["value"], f"kb_contact:{kid}", RESTRICTED))
        # --- designation
        desig = {"nk48": None, "taei": None}
        ids_des = []
        for t in tr:
            if t.get("nk48_listed") is not None:
                desig["nk48"] = "listed" if t["nk48_listed"] else (desig["nk48"] or "unknown")
                ids_des.append(t["sid"])
            if t.get("taei_listed") is not None:
                desig["taei"] = "listed" if t["taei_listed"] else (desig["taei"] or "unknown")
        # --- capability leads (unverified only)
        leads = []
        # Knowledge-base leads attach through the NK48 id of the trauma row that resolves to this hospital.
        for kid in kb_ids:
            for lead in kb_leads.get(kid, []):
                if lead["identity_status"] == "matched_high":
                    leads.append(
                        (
                            "kb_lead",
                            lead["capability_code"],
                            lead["lead_id"],
                            lead["source_id"],
                            GROUP_LICENCE["kb_pack"],
                        )
                    )
        for o in ot:
            for claim in o["claims"]:
                leads.append(("vf_claim", claim, o["sid"], "vf", o["licence"]))
        # --- identity
        groups = {GROUP_OF["release"]}
        for t in tr:
            groups.add(GROUP_OF["nk48"])
        for o in ot:
            groups.add(o["group"])
        for kid in kb_ids:
            if kb_coords.get(kid, {}).get("usable"):
                groups.add("nk48_directory")
        matched_ids = sorted({o["sid"] for o in ot} | {t["sid"] for t in tr})
        row = build_row(
            rid,
            R,
            tr,
            ot,
            name_c,
            dist_vals,
            own_vals,
            pref,
            cstatus,
            members,
            cflag,
            public_coord,
            phone_c,
            web_c,
            desig,
            ids_des,
            leads,
            groups,
            matched_ids,
        )
        rows.append(row)
    return rows


def dedupe_vals(vals):
    """vals: list of (value, sid, licence, status). Returns chosen (first by priority), sids, conflicts."""
    if not vals:
        return None, [], 0
    first = vals[0]
    norm = lambda v: normalise_text(str(v))
    agree = [v for v in vals if norm(v[0]) == norm(first[0])]
    conflicts = len({norm(v[0]) for v in vals}) - 1
    return first, [v[1] for v in agree], conflicts


def field_from(vals, public: bool):
    """Return (value, sids, licence, status, conflicts) for chosen value; public restricts to eligible values."""
    pool = [v for v in vals if (v[2] in PUBLIC_LICENCES or not public)]
    first, sids, conflicts = dedupe_vals(pool)
    if first is None:
        return "", "", "", "unknown", 0
    return first[0], "|".join(sids), first[2], first[3], conflicts


def build_row(
    rid,
    R,
    tr,
    ot,
    name_c,
    dist_vals,
    own_vals,
    pref,
    cstatus,
    members,
    cflag,
    public_coord,
    phone_c,
    web_c,
    desig,
    ids_des,
    leads,
    groups,
    matched_ids,
):
    row: dict = {"hospital_id": rid}
    # name (chosen: release, then trauma directory, then sources)
    nv = [(v[1], v[2], v[4], v[5]) for v in name_c]
    val, _sids, lic, st, conf = field_from(nv, public=False)
    row.update(
        name=val,
        name_source_ids="|".join(v[2] for v in name_c),
        name_licence=lic,
        name_status=st,
        name_conflicts=conf,
    )
    pv, _psids, _plic, _pst, _ = field_from(nv, public=True)
    row["name_public"] = pv
    # district
    dv = [(v[0], v[1], v[2], v[3]) for v in dist_vals]
    val, _sids, lic, st, conf = field_from(dv, public=False)
    row.update(
        district=val,
        district_source_ids="|".join(v[1] for v in dist_vals),
        district_licence=lic,
        district_status=st if val else "unknown",
        district_conflicts=conf,
    )
    pv, _, _, _, _ = field_from(dv, public=True)
    row["district_public"] = pv
    # facility and ownership
    row["facility_type_release"] = R.get("facility_release") or "unknown"
    row["facility_type_hints"] = " | ".join(
        sorted({f"{o['source']}:{o['facility_hint']}" for o in ot if o.get("facility_hint")})
    )
    ov = [(v[0], v[1], v[2], v[3]) for v in own_vals]
    val, _sids, lic, st, conf = field_from(ov, public=False)
    row.update(
        ownership=val or "unknown",
        ownership_source_ids="|".join(v[1] for v in own_vals),
        ownership_licence=lic or "not_applicable",
        ownership_status=st if val else "unknown",
    )
    pv, _, _, _, _ = field_from(ov, public=True)
    row["ownership_public"] = pv or "unknown"
    # coordinates
    # Flags from rejected coordinates travel with the row so an excluded value is never silent.
    rejected = sorted(
        {f for src in [R] + tr for f in src["coord_flags"] if f not in ("",)}
        | {f for o in ot for f in o["coord_flags"]}
    )
    rejected_txt = ";".join(f for f in rejected if f.startswith(("outside", "coordinate_invalid")))
    if pref is not None:
        row.update(
            lat=f"{pref['lat']:.6f}",
            lon=f"{pref['lon']:.6f}",
            coord_status=cstatus,
            coord_groups="|".join(sorted({m["group"] for m in members})),
            coord_source_ids="|".join(sorted(m["sid"] for m in members)),
            coord_licence=pref["licence"],
            coord_state_status="source_listed_unverified",
            coord_flags=";".join(x for x in [cflag, rejected_txt] if x),
        )
    else:
        row.update(
            lat="",
            lon="",
            coord_status="unknown",
            coord_groups="",
            coord_source_ids="",
            coord_licence="not_applicable",
            coord_state_status="unknown",
            coord_flags=";".join(x for x in [rejected_txt or "coordinate_missing"] if x),
        )
    if public_coord is not None:
        row.update(
            lat_public=f"{public_coord['lat']:.6f}",
            lon_public=f"{public_coord['lon']:.6f}",
            coord_public_source=public_coord["sid"],
        )
    else:
        row.update(lat_public="", lon_public="", coord_public_source="")
    # phones (all distinct values, with sources)
    phone_map: dict[str, list] = defaultdict(list)
    for ph, sid, lic in phone_c:
        if ph["e164"]:
            phone_map[ph["e164"]].append((sid, lic, ph["label"]))
        else:
            phone_map[f"raw:{ph['national']}"].append((sid, lic, ph["label"]))
    phones = sorted(phone_map)
    row["phone_values"] = ";".join(phones)
    row["phone_source_ids"] = ";".join(
        f"{p}<{','.join(sorted({s for s, _, _ in phone_map[p]}))}>" for p in phones
    )
    row["phone_licence"] = (
        most_restrictive([lic for lst in phone_map.values() for _, lic, _ in lst])
        if phones
        else "not_applicable"
    )
    row["phone_status"] = "source_listed_unverified" if phones else "unknown"
    row["phone_verified"] = "false" if phones else ""
    pub_phones = sorted(
        {
            p
            for p, lst in phone_map.items()
            if any(lic in PUBLIC_LICENCES for _, lic, _ in lst) and not p.startswith("raw:")
        }
    )
    row["phone_values_public"] = ";".join(pub_phones)
    # websites
    wmap: dict[str, list] = defaultdict(list)
    for w, sid, lic in web_c:
        wmap[w].append((sid, lic))
    row["website_values"] = ";".join(sorted(wmap))
    row["website_source_ids"] = ";".join(
        f"{w}<{','.join(sorted({s for s, _ in wmap[w]}))}>" for w in sorted(wmap)
    )
    row["website_licence"] = (
        most_restrictive([lic for lst in wmap.values() for _, lic in lst])
        if wmap
        else "not_applicable"
    )
    row["website_status"] = "source_listed_unverified" if wmap else "unknown"
    row["website_values_public"] = ";".join(
        sorted(w for w, lst in wmap.items() if any(l in PUBLIC_LICENCES for _, l in lst))
    )
    # contacts summary
    contact_sources = sorted(
        {
            sid.split(":")[0]
            for sid in [s for s, _, _ in [x for lst in phone_map.values() for x in lst]]
            + [s for lst in wmap.values() for s, _ in lst]
        }
    )
    row["contact_sources"] = "|".join(contact_sources)
    row["has_contact"] = "1" if (phones or wmap) else "0"
    # designation
    row.update(
        nk48_listed=desig["nk48"] or "unknown",
        taei_listed=desig["taei"] or "unknown",
        designation_source_ids="|".join(ids_des),
        designation_licence=RESTRICTED if ids_des else "not_applicable",
        designation_status="documented_listed"
        if (desig["nk48"] == "listed" or desig["taei"] == "listed")
        else "unknown",
    )
    row["nk48_or_taei"] = "1" if (desig["nk48"] == "listed" or desig["taei"] == "listed") else "0"
    # capability leads
    kb_leads_ids = [l[2] for l in leads if l[0] == "kb_lead"]
    vf_claims = [l[1] for l in leads if l[0] == "vf_claim"]
    row.update(
        capability_lead_count=len(leads),
        capability_lead_kb_count=len(kb_leads_ids),
        capability_lead_vf_count=len(vf_claims),
        capability_status="unverified_lead" if leads else "unknown",
        capability_licence=most_restrictive([l[4] for l in leads]) if leads else "not_applicable",
        capability_lead_ids="|".join(sorted({f"{l[3]}:{l[1]}" for l in leads})[:200]),
        capability_public="",
    )
    # identity and overlap
    confirmed = (
        {GROUP_OF["release"]}
        | ({GROUP_OF["nk48"]} if tr else set())
        | {o["group"] for o in ot if "coords_lt_500m" in (o.get("match_basis") or "")}
    )
    row.update(
        identity_source_ids="|".join(matched_ids),
        source_groups="|".join(sorted(groups)),
        source_group_count=len(groups),
        overlap_multi_source=1 if len(groups) >= 2 else 0,
        overlap_coordinate_confirmed=1 if len(confirmed) >= 2 else 0,
        identity_review_ids="",
        operational_status="unknown",
    )
    # licence summary for the whole row (most restrictive among contributing fields)
    lic_list = [
        row["name_licence"],
        row["district_licence"],
        row["coord_licence"],
        row["phone_licence"],
        row["website_licence"],
        row["designation_licence"],
        row["capability_licence"],
    ]
    row["licence_summary"] = (
        most_restrictive([x for x in lic_list if x not in ("", "not_applicable")])
        if any(x not in ("", "not_applicable") for x in lic_list)
        else "not_applicable"
    )
    row["release_name"] = R["name_raw"] or ""
    return row


CANONICAL_COLUMNS = [
    "hospital_id",
    "name",
    "name_source_ids",
    "name_licence",
    "name_status",
    "name_conflicts",
    "district",
    "district_source_ids",
    "district_licence",
    "district_status",
    "district_conflicts",
    "facility_type_release",
    "facility_type_hints",
    "ownership",
    "ownership_source_ids",
    "ownership_licence",
    "ownership_status",
    "lat",
    "lon",
    "coord_status",
    "coord_groups",
    "coord_source_ids",
    "coord_licence",
    "coord_state_status",
    "coord_flags",
    "phone_values",
    "phone_source_ids",
    "phone_licence",
    "phone_status",
    "phone_verified",
    "website_values",
    "website_source_ids",
    "website_licence",
    "website_status",
    "contact_sources",
    "has_contact",
    "nk48_listed",
    "taei_listed",
    "designation_source_ids",
    "designation_licence",
    "designation_status",
    "nk48_or_taei",
    "capability_lead_count",
    "capability_lead_kb_count",
    "capability_lead_vf_count",
    "capability_status",
    "capability_licence",
    "capability_lead_ids",
    "identity_source_ids",
    "source_groups",
    "source_group_count",
    "overlap_multi_source",
    "overlap_coordinate_confirmed",
    "identity_review_ids",
    "operational_status",
    "licence_summary",
    "release_name",
]

PUBLIC_COLUMNS = [
    "hospital_id",
    "name_public",
    "district_public",
    "ownership_public",
    "lat_public",
    "lon_public",
    "coord_public_source",
    "phone_values_public",
    "website_values_public",
    "operational_status",
]


def public_projection(row: dict) -> dict:
    """Only fields whose chosen (or alternative eligible) source licence is public-eligible are written.

    Restricted fields are blank. Capability leads are never public (they are unverified and restricted).
    """
    out = {k: "" for k in PUBLIC_COLUMNS}
    out["hospital_id"] = row["hospital_id"]
    out["name_public"] = row.get("name_public", "")
    out["district_public"] = row.get("district_public", "")
    out["ownership_public"] = row.get("ownership_public", "unknown")
    out["lat_public"] = row.get("lat_public", "")
    out["lon_public"] = row.get("lon_public", "")
    out["coord_public_source"] = row.get("coord_public_source", "")
    out["phone_values_public"] = row.get("phone_values_public", "")
    out["website_values_public"] = row.get("website_values_public", "")
    out["operational_status"] = "unknown"
    return out


def coverage(rows_iter) -> dict:
    n = coords = contact = desig = lead = overlap = confirmed = 0
    for r in rows_iter:
        n += 1
        coords += 1 if r["coords"] else 0
        contact += 1 if r["contact"] else 0
        desig += 1 if r["desig"] else 0
        lead += 1 if r["lead"] else 0
        overlap += 1 if r["overlap"] else 0
        confirmed += 1 if r["confirmed"] else 0
    return {
        "hospitals": n,
        "with_coordinates": coords,
        "with_contact": contact,
        "with_nk48_or_taei": desig,
        "with_unverified_capability_lead": lead,
        "with_multi_source_overlap": overlap,
        "with_multi_source_overlap_coordinate_confirmed": confirmed,
    }


def canonical_metrics(rows: list[dict]) -> dict:
    return coverage(
        {
            "coords": r["lat"] != "",
            "contact": r["has_contact"] == "1",
            "desig": r["nk48_or_taei"] == "1",
            "lead": r["capability_lead_count"] > 0,
            "overlap": r["overlap_multi_source"] == 1,
            "confirmed": r["overlap_coordinate_confirmed"] == 1,
        }
        for r in rows
    )


def trauma_metrics(trauma: list[dict], rows_by_id: dict[str, dict]) -> dict:
    items = []
    for t in trauma:
        rid = t.get("matched_release")
        if rid and rid in rows_by_id:
            r = rows_by_id[rid]
            items.append(
                {
                    "coords": r["lat"] != "",
                    "contact": r["has_contact"] == "1",
                    "desig": r["nk48_or_taei"] == "1",
                    "lead": r["capability_lead_count"] > 0,
                    "overlap": r["overlap_multi_source"] == 1,
                    "confirmed": r["overlap_coordinate_confirmed"] == 1,
                }
            )
        else:
            items.append(
                {
                    "coords": bool(t["usable"]),
                    "contact": bool(t["phones"]),
                    "desig": bool(t.get("nk48_listed") or t.get("taei_listed")),
                    "lead": False,
                    "overlap": False,
                    "confirmed": False,
                }
            )
    return coverage(items)


# --------------------------------------------------------------------------- outputs


def write_csv(path: Path, rows: list[dict], columns: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in columns})


def write_outputs(releases, trauma, others, canonical, public_rows):
    STAGING.mkdir(parents=True, exist_ok=True)
    write_csv(STAGING / "hospitals_canonical.csv", canonical, CANONICAL_COLUMNS)
    write_csv(STAGING / "hospitals_public_projection.csv", public_rows, PUBLIC_COLUMNS)
    all_recs = []
    for rec in trauma + others + list(releases.values()):
        all_recs.append(
            {
                "sid": rec["sid"],
                "source": rec["source"],
                "group": rec["group"],
                "raw_id": rec["raw_id"],
                "name_clean": rec["name_clean"] or "",
                "district": rec["district"] or "",
                "district_how": rec["district_how"],
                "lat": "" if rec["lat"] is None else rec["lat"],
                "lon": "" if rec["lon"] is None else rec["lon"],
                "coord_flags": ";".join(rec["coord_flags"]),
                "in_scope": int(bool(rec["in_scope"])),
                "scope_note": rec.get("scope_note", ""),
                "phones_n": len(rec["phones"]),
                "websites_n": len(rec["websites"]),
                "claims_n": len(rec["claims"]),
                "identity": rec.get("identity", "")
                or ("release_baseline" if rec["source"] == "release" else ""),
                "identity_reason": rec.get("identity_reason", ""),
                "matched_release": rec.get("matched_release") or "",
                "match_basis": rec.get("match_basis", ""),
                "match_score": rec.get("match_score") or "",
                "licence": rec["licence"],
            }
        )
    cols_all = [
        "sid",
        "source",
        "group",
        "raw_id",
        "name_clean",
        "district",
        "district_how",
        "lat",
        "lon",
        "coord_flags",
        "in_scope",
        "scope_note",
        "phones_n",
        "websites_n",
        "claims_n",
        "identity",
        "identity_reason",
        "matched_release",
        "match_basis",
        "match_score",
        "licence",
    ]
    write_csv(STAGING / "source_records_normalised.csv", all_recs, cols_all)
    id_rows = [r for r in all_recs if r["source"] != "release"]
    write_csv(STAGING / "identity_map.csv", id_rows, cols_all)
    review = []
    for rec in trauma + others:
        if rec.get("identity") == "review":
            review.append(
                {
                    "sid": rec["sid"],
                    "source": rec["source"],
                    "raw_id": rec["raw_id"],
                    "name_clean": rec["name_clean"] or "",
                    "district": rec["district"] or "",
                    "lat": "" if rec["lat"] is None else rec["lat"],
                    "lon": "" if rec["lon"] is None else rec["lon"],
                    "reason": rec.get("identity_reason", ""),
                    "candidate_hospital_ids": rec.get("review_candidates", ""),
                    "candidate_detail": rec.get("review_notes", ""),
                }
            )
    write_csv(
        STAGING / "identity_review.csv",
        review,
        [
            "sid",
            "source",
            "raw_id",
            "name_clean",
            "district",
            "lat",
            "lon",
            "reason",
            "candidate_hospital_ids",
            "candidate_detail",
        ],
    )
    write_csv(
        STAGING / "district_mapping.csv", DISTRICT_MAP_ROWS, ["source", "raw", "canonical", "how"]
    )
    return review


def pct(n, d):
    return round(100.0 * n / d, 1) if d else 0.0


def summarise(
    releases,
    trauma,
    others,
    canonical,
    identity_counts,
    cov_trauma,
    cov_state,
    coord_stats,
    kb_counts,
):
    per_source = {}
    for src in ("hf", "nic", "hdx", "vf", "nk48"):
        recs = [r for r in (trauma + others) if r["source"] == src]
        ident = Counter(r.get("identity") or "not_assessed" for r in recs)
        reasons = Counter(
            r.get("identity_reason", "")
            for r in recs
            if r.get("identity") in ("review", "unmatched")
        )
        per_source[src] = {
            "records_loaded_in_scope": sum(1 for r in recs if r["in_scope"]),
            "records_out_of_scope": sum(1 for r in recs if not r["in_scope"]),
            "matched_high": ident.get("matched_high", 0),
            "review": ident.get("review", 0),
            "unmatched": ident.get("unmatched", 0),
            "review_reasons": dict(reasons),
            "coords_usable": sum(1 for r in recs if r["usable"]),
            "coords_flags": dict(Counter(f for r in recs for f in r["coord_flags"])),
            "phones_clean_values": sum(len(r["phones"]) for r in recs),
            "websites_clean_values": sum(len(r["websites"]) for r in recs),
            "capability_claims_unverified": sum(len(r["claims"]) for r in recs),
        }
    return {
        "generated_on": date.today().isoformat(),
        "release_hospitals": len(releases),
        "per_source": per_source,
        "cleaning_steps": {k: dict(v) for k, v in STATS.items()},
        "identity_counts": identity_counts,
        "coverage": {"trauma_779": cov_trauma, "statewide_release": cov_state},
        "coordinates": coord_stats,
        "kb": kb_counts,
        "rules": {
            "match_radius_m": MATCH_RADIUS_M,
            "name_threshold": NAME_THRESHOLD,
            "public_licences": sorted(PUBLIC_LICENCES),
        },
    }


def write_reports(summary: dict, canonical: list[dict]) -> None:
    s = summary
    lines = [
        "# Merge quality report (local staging, row data excluded)",
        "",
        f"Generated {s['generated_on']} by scripts/v2/merge_hospital_sources.py. Release hospitals: {s['release_hospitals']}.",
        "",
        "## Per-source counts",
        "",
        "| source | in scope | matched_high | review | unmatched | usable coords |",
        "|---|---|---|---|---|---|",
    ]
    for src, d in s["per_source"].items():
        lines.append(
            f"| {src} | {d['records_loaded_in_scope']} | {d['matched_high']} | {d['review']} | "
            f"{d['unmatched']} | {d['coords_usable']} |"
        )
    lines += ["", "## Coverage", "", "| metric | trauma 779 | statewide 2,569 |", "|---|---|---|"]
    for k in (
        "with_coordinates",
        "with_contact",
        "with_nk48_or_taei",
        "with_unverified_capability_lead",
        "with_multi_source_overlap",
        "with_multi_source_overlap_coordinate_confirmed",
    ):
        lines.append(
            f"| {k} | {s['coverage']['trauma_779'][k]} | {s['coverage']['statewide_release'][k]} |"
        )
    lines += [
        "",
        "## Coordinates",
        "",
        json.dumps(s["coordinates"], indent=2),
        "",
        "## Cleaning steps",
        "",
        "```json",
        json.dumps(s["cleaning_steps"], indent=2),
        "```",
        "",
    ]
    (STAGING / "merge_quality_report.md").write_text("\n".join(lines), encoding="utf-8")
    (STAGING / "merge_quality_summary.json").write_text(
        json.dumps(s, indent=2, ensure_ascii=False), encoding="utf-8"
    )


def write_docs_summary(summary: dict) -> None:
    """Tracked summary: counts only. No names, phone numbers, coordinates or row data."""
    s = summary
    lines = [
        "# Hospital source merge: quality summary",
        "",
        "Counts only. Row data stays local under `data/statewide/staging/` (git-ignored). Produced by",
        "`scripts/v2/merge_hospital_sources.py`. Licence status travels with every field; third-party capability",
        "claims are unverified leads; operational status is unknown for all hospitals; coordinates are",
        "source-listed, not verified.",
        "",
        "## Per-source identity outcomes",
        "",
        "| source | in scope | matched_high | review | unmatched |",
        "|---|---|---|---|---|",
    ]
    for src, d in s["per_source"].items():
        lines.append(
            f"| {src} | {d['records_loaded_in_scope']} | {d['matched_high']} | {d['review']} | {d['unmatched']} |"
        )
    lines += [
        "",
        "## Coverage",
        "",
        "| metric | 779 trauma hospitals | statewide (2,569) |",
        "|---|---|---|",
    ]
    for k in (
        "with_coordinates",
        "with_contact",
        "with_nk48_or_taei",
        "with_unverified_capability_lead",
        "with_multi_source_overlap",
        "with_multi_source_overlap_coordinate_confirmed",
    ):
        lines.append(
            f"| {k} | {s['coverage']['trauma_779'][k]} | {s['coverage']['statewide_release'][k]} |"
        )
    lines += [
        "",
        "## Licence gating",
        "",
        (
            "- Public projection includes only fields from public-eligible licences "
            "(open_licence_verified, attribution_share_alike)."
        ),
        (
            "- Release, NK48/TAEI, NIC, Virtue Foundation and knowledge-base data are "
            "permission_required_unresolved and do not reach the public projection."
        ),
        "",
    ]
    DOC_SUMMARY.parent.mkdir(parents=True, exist_ok=True)
    DOC_SUMMARY.write_text("\n".join(lines), encoding="utf-8")


# --------------------------------------------------------------------------- main


def main() -> int:
    global GROUP_LICENCE
    sys.stdout.reconfigure(encoding="utf-8")
    GROUP_LICENCE = load_licences()
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    releases = load_release(con)
    con.close()
    trauma = load_trauma()
    kb_coords, kb_contacts, kb_leads, _ = load_kb()
    others = load_hf() + load_nic() + load_hdx() + load_vf()
    for src, recs in (
        ("hf", [r for r in others if r["source"] == "hf"]),
        ("nic", [r for r in others if r["source"] == "nic"]),
        ("hdx", [r for r in others if r["source"] == "hdx"]),
        ("vf", [r for r in others if r["source"] == "vf"]),
        ("nk48", trauma),
    ):
        record_duplicates(src, recs)

    identity_counts = run_identity(releases, trauma, others)
    canonical = build_canonical(releases, trauma, others, kb_coords, kb_contacts, kb_leads)
    rows_by_id = {r["hospital_id"]: r for r in canonical}
    public_rows = [public_projection(r) for r in canonical]
    review = write_outputs(releases, trauma, others, canonical, public_rows)
    coord_stats = {
        "release_hospitals_with_coordinates": sum(1 for r in canonical if r["lat"] != ""),
        "agreed_multi_source": sum(
            1 for r in canonical if r["coord_status"] == "agreed_multi_source"
        ),
        "single_source": sum(1 for r in canonical if r["coord_status"] == "single_source"),
        "conflict_gt_500m": sum(
            1 for r in canonical if "coordinate_conflict_gt_500m" in r["coord_flags"]
        ),
        "public_coordinate_available": sum(1 for r in canonical if r["lat_public"] != ""),
        "trauma_rows_coordinate_flags": dict(Counter(f for t in trauma for f in t["coord_flags"])),
    }
    resolved = {t["raw_id"]: t.get("matched_release") for t in trauma}
    kb_counts = {
        "coordinate_rows": len(kb_coords),
        "coordinate_release_id_agrees_with_key": sum(
            1
            for k, v in kb_coords.items()
            if v["release_id"] and resolved.get(k) == v["release_id"]
        ),
        "coordinate_release_id_disagrees": sum(
            1
            for k, v in kb_coords.items()
            if v["release_id"] and resolved.get(k) != v["release_id"]
        ),
        "contact_values": sum(len(v) for v in kb_contacts.values()),
        "positive_capability_leads": sum(len(v) for v in kb_leads.values()),
        "positive_leads_identity_matched_high": sum(
            1 for v in kb_leads.values() for lead in v if lead["identity_status"] == "matched_high"
        ),
        "positive_leads_release_id_agrees_with_key": sum(
            1
            for k, v in kb_leads.items()
            for lead in v
            if lead["identity_status"] == "matched_high" and resolved.get(k) == lead["release_id"]
        ),
    }
    cov_trauma = trauma_metrics(trauma, rows_by_id)
    cov_state = canonical_metrics(canonical)
    summary = summarise(
        releases,
        trauma,
        others,
        canonical,
        identity_counts,
        cov_trauma,
        cov_state,
        coord_stats,
        kb_counts,
    )
    write_reports(summary, canonical)
    write_docs_summary(summary)
    print(
        json.dumps(
            {
                "release": len(releases),
                "trauma": len(trauma),
                "others": len(others),
                "identity": identity_counts,
                "coverage_trauma": cov_trauma,
                "coverage_statewide": cov_state,
                "review_rows": len(review),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
