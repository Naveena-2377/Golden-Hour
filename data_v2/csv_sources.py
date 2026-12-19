"""Parse the three CMCHIS CSV exports into schema-shaped hospital records.

Inputs (read only): NK-48 directory, speciality-wise list and TPA empanelment master under
``data/statewide/raw/``. Each file is checked against ``manifest.json`` (SHA-256, record count,
column layout) before parsing.

Rules applied (data contract sections 2, 4 and 6):
- Raw strings are kept in evidence claims; typed values are derived, never guessed.
- Coordinates: only a plain decimal pair (optionally with an explicit matching hemisphere letter
  or a trailing quote/period artefact) inside the Tamil Nadu box is accepted. Everything else is
  rejected with a reason code.
- District spellings map to the 38 official names; unknown spellings give ``None`` plus a reason.
- Identity: rows sharing an entity_code are merged only when normalized name and district agree
  (and pincode, where both rows carry one). Otherwise they stay separate and an identity review
  entry is created.
- Scheme flags and NK-48 levels are scheme listings, not capability or readiness evidence.

Row numbers are 1-based data record indexes (the header is not counted).
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from data_v2.districts import DISTRICT_SPELLINGS, normalize_district

REPO_ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = REPO_ROOT / "data" / "statewide" / "raw"
MANIFEST_FILENAME = "manifest.json"
VALID_ENTITY_CODE = re.compile(r"[A-Z]+_\d+")

NK48_SOURCE_ID = "cmchis_nk48_csv"
SPECIALITY_SOURCE_ID = "cmchis_speciality_csv"
TPA_SOURCE_ID = "cmchis_empanelment_csv"
SOURCE_KEYS = {"nk48": NK48_SOURCE_ID, "speciality": SPECIALITY_SOURCE_ID, "tpa": TPA_SOURCE_ID}
EVIDENCE_PREFIX = {"nk48": "nk48", "speciality": "spec", "tpa": "tpa"}
ROW_COUNTS = {"nk48": 773, "speciality": 1835, "tpa": 2168}

NK48_COLUMNS = (
    "id", "s_no", "tpa", "entity_code", "hospital_name", "district", "directorate", "level",
    "latitude", "longitude", "distance", "created_on", "updated_on",
)
SPECIALITY_COLUMNS = (
    "id", "s_no", "tpa", "entity_code", "hospital_name", "district", "subentities",
    "single_multi", "pvt_govt", "directrate", "edc", "edc_date", "year", "created_on",
    "updated_on",
)
TPA_BASE_COLUMNS = (
    "s_no", "tpa", "entity_code", "hospital_name", "address", "district", "subentities",
    "single_multi", "pvt_govt", "directrate", "edc", "edc_date", "year", "grade",
)
TPA_FLAG_COLUMNS = (
    "bariatric_surgery", "cardiology", "cardiothoracic_surgeries", "dermatology", "ent",
    "endocrinology", "follow_up_procedure", "gastroenterology", "general_medicine",
    "general_surgery", "genitourinary_surgery", "gynaecology_obstetric_surgery", "haemotology",
    "hepatology", "infectious_diseases", "interventional_cardiology",
    "interventional_radiology", "medical_oncology", "neonatology", "nephrology", "neurology",
    "neurosurgery", "ofms", "ophthalmology_surgeries", "orthopedics",
    "paediatric_intensive_care", "paediatric_surgeries", "paediatrics", "plastic_surgery",
    "pmr", "psychiatry", "pulmonology", "radiation_oncology", "rehabilitation", "rheumatology",
    "spine", "surgical_gastro_enterology", "surgical_oncology", "vascular_surgeries",
    "joint_replacement",
)
TPA_COLUMNS = TPA_BASE_COLUMNS + TPA_FLAG_COLUMNS

LAT_RANGE = (8.0, 13.7)
LON_RANGE = (76.2, 80.4)
TN_PINCODE_RANGE = (600000, 643999)

_FACILITY_BY_SUBENTITY = {
    "pvt hospital": "hospital",
    "phc": "phc",
    "govt phc": "phc",
    "uphc": "uphc",
    "chc": "chc",
    "sub-district hospital": "sub_district_hospital",
    "district hospital": "district_hospital",
    "medical college hospital": "medical_college_hospital",
    "super specialty hospital": "specialty_hospital",
    "pvt autism": "other",
    "autism": "other",
    "mch- attached institution": "other",
}

_SPECIALTY_LISTING_NOTE = (
    "scheme specialty listing; not equipment, on-duty staff or emergency readiness"
)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def clean_text(value: str | None) -> str:
    """Collapse whitespace and control characters; no content is removed otherwise."""
    if not value:
        return ""
    value = re.sub(r"[\x00-\x1f\x7f]", " ", value.replace("\xa0", " "))
    return " ".join(value.split())


def _nonblank(value: str | None) -> str | None:
    cleaned = clean_text(value)
    return cleaned or None


def normalize_tpa(raw: str | None) -> str | None:
    """Scheme payer code: upper case, spaces removed (``HI TPA`` -> ``HITPA``)."""
    if not raw:
        return None
    return re.sub(r"\s+", "", raw).upper() or None


def parse_level(raw: str | None) -> int | None:
    match = re.fullmatch(r"\s*Level\s*([1-9])\s*", raw or "", flags=re.IGNORECASE)
    return int(match.group(1)) if match else None


def parse_year(raw: str | None) -> int | None:
    text = (raw or "").strip()
    return int(text) if re.fullmatch(r"\d{4}", text) else None


def ownership_from_directorate(raw: str | None) -> str:
    key = clean_text(raw).casefold()
    if key.startswith(("govt", "gov")):
        return "gov"
    if key.startswith(("pvt", "private")):
        return "private"
    return "unknown"


def speciality_type_from_single_multi(raw: str | None) -> str:
    key = clean_text(raw).casefold()
    if not key:
        return "unknown"
    if key == "single":
        return "single"
    if key in ("multi", "multiple"):
        return "multi"
    return "other"


def facility_type_from_subentity(raw: str | None) -> str:
    key = clean_text(raw).casefold()
    return _FACILITY_BY_SUBENTITY.get(key, "unknown") if key else "unknown"


def pincode_from_address(address: str | None) -> tuple[str | None, str | None]:
    """Return the single Tamil Nadu PIN in an address, or ``(None, reason)``."""
    if not address:
        return None, "no_address"
    candidates = {
        int(match)
        for match in re.findall(r"(?<!\d)(\d{6})(?!\d)", address)
        if TN_PINCODE_RANGE[0] <= int(match) <= TN_PINCODE_RANGE[1]
    }
    if not candidates:
        return None, "no_pincode"
    if len(candidates) > 1:
        return None, "ambiguous_pincode"
    return str(candidates.pop()), None


def _name_phrases() -> tuple[str, ...]:
    phrases: set[str] = set()
    for canonical, spellings in DISTRICT_SPELLINGS.items():
        for spelling in (canonical, *spellings):
            phrases.add(_name_tokens_text(spelling))
    return tuple(sorted((p for p in phrases if p), key=len, reverse=True))


def _name_tokens_text(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).casefold().replace("&", " and ")
    return " ".join(re.sub(r"[\W_]+", " ", folded).split())


_DISTRICT_PHRASES = _name_phrases()


def name_key(name: str) -> str:
    """Comparison key for names: case, punctuation, ``TN`` and district words removed."""
    padded = f" {_name_tokens_text(name)} "
    for phrase in _DISTRICT_PHRASES:
        needle = f" {phrase} "
        while needle in padded:
            padded = padded.replace(needle, " ")
    tokens = [token for token in padded.split() if token != "tn"]
    return " ".join(tokens)


# ---------------------------------------------------------------------------
# Coordinates
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Coordinate:
    lat: float
    lon: float


@dataclass(frozen=True)
class CoordinateResult:
    coordinate: Coordinate | None
    reason: str  # "accepted", "accepted_after_cleanup", or a rejection code
    lat_raw: str
    lon_raw: str

    @property
    def accepted(self) -> bool:
        return self.coordinate is not None


def _clean_axis(raw: str, axis: str) -> tuple[float | None, str, bool]:
    """Return (value, code, cleaned). ``axis`` is ``lat`` or ``lon``."""
    text = (raw or "").replace("\xa0", " ").strip()
    if not text:
        return None, "blank", False
    if text in ("-", "--"):
        return None, "placeholder", False
    cleaned = False
    stripped = text.rstrip("'’\"` .").strip()
    if stripped != text:
        cleaned = True
    text = stripped
    hemisphere_match = re.fullmatch(r"([0-9. ]+?)\s*\.?\s*([A-Za-z])", text)
    if hemisphere_match:
        letter = hemisphere_match.group(2).upper()
        expected = "N" if axis == "lat" else "E"
        if letter not in ("N", "S", "E", "W"):
            return None, "unrecognised_suffix", False
        if letter != expected:
            return None, "wrong_hemisphere", False
        text = hemisphere_match.group(1).strip()
        cleaned = True
    elif re.search(r"[A-Za-z]", text):
        return None, "non_numeric", False
    if re.fullmatch(r"-?\d+", text):
        return None, "integer_only", False
    if re.fullmatch(r"-?\d+\.\d+", text) is None:
        if text.count(".") > 1:
            return None, "multiple_decimal_points", False
        return None, "non_numeric", False
    value = float(text)
    low, high = LAT_RANGE if axis == "lat" else LON_RANGE
    if not low <= value <= high:
        return None, "out_of_bounds", False
    return value, "accepted", cleaned


def clean_coordinates(lat_raw: str | None, lon_raw: str | None) -> CoordinateResult:
    """Accept a Tamil Nadu lat/lon pair or return a rejection reason. Never guesses."""
    lat_raw = lat_raw or ""
    lon_raw = lon_raw or ""
    lat, lat_code, lat_cleaned = _clean_axis(lat_raw, "lat")
    lon, lon_code, lon_cleaned = _clean_axis(lon_raw, "lon")
    if lat is None or lon is None:
        parts = []
        if lat is None:
            parts.append(f"latitude:{lat_code}")
        if lon is None:
            parts.append(f"longitude:{lon_code}")
        return CoordinateResult(None, ";".join(parts), lat_raw, lon_raw)
    reason = "accepted_after_cleanup" if (lat_cleaned or lon_cleaned) else "accepted"
    return CoordinateResult(Coordinate(lat, lon), reason, lat_raw, lon_raw)


# ---------------------------------------------------------------------------
# Typed records
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class NK48Record:
    source_key: str
    row_number: int
    row_id: str
    entity_code: str
    name: str
    district_raw: str
    district: str | None
    district_reason: str | None
    directorate_raw: str
    level_raw: str
    level: int | None
    tpa_raw: str
    tpa: str | None
    coordinates: CoordinateResult
    distance_raw: str
    created_on: str
    updated_on: str
    raw: dict[str, str] = field(repr=False)


@dataclass(frozen=True)
class SpecialityRecord:
    source_key: str
    row_number: int
    row_id: str
    s_no_raw: str
    entity_code: str
    name: str
    district_raw: str
    district: str | None
    district_reason: str | None
    tpa_raw: str
    tpa: str | None
    subentities_raw: str
    single_multi_raw: str
    pvt_govt_raw: str
    directorate_raw: str
    edc_raw: str
    edc_date_raw: str
    year_raw: str
    year: int | None
    created_on: str
    updated_on: str
    raw: dict[str, str] = field(repr=False)


@dataclass(frozen=True)
class TpaRecord:
    source_key: str
    row_number: int
    s_no_raw: str
    entity_code: str
    name: str
    address: str | None
    pincode: str | None
    pincode_reason: str | None
    district_raw: str
    district: str | None
    district_reason: str | None
    tpa_raw: str
    tpa: str | None
    subentities_raw: str
    single_multi_raw: str
    pvt_govt_raw: str
    directorate_raw: str
    edc_raw: str
    edc_date_raw: str
    year_raw: str
    year: int | None
    grade_raw: str
    flags: dict[str, bool | None]
    raw: dict[str, str] = field(repr=False)


Record = NK48Record | SpecialityRecord | TpaRecord


def _read_rows(path: Path, expected_columns: tuple[str, ...]) -> list[tuple[int, dict[str, str]]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        header = tuple(next(reader))
        if header != expected_columns:
            raise ValueError(f"{path.name}: header does not match the expected layout")
        rows: list[tuple[int, dict[str, str]]] = []
        for row_number, values in enumerate(reader, start=1):
            if len(values) != len(header):
                raise ValueError(f"{path.name}: data row {row_number} has {len(values)} fields")
            rows.append((row_number, dict(zip(header, values, strict=True))))
    return rows


def _entity_code(raw: dict[str, str]) -> str:
    """Trim all whitespace (padding appears as spaces, tabs and NBSP). Validity is checked later."""
    return re.sub(r"\s+", "", raw["entity_code"])


def parse_nk48(path: Path) -> list[NK48Record]:
    records = []
    for row_number, raw in _read_rows(path, NK48_COLUMNS):
        district, reason = normalize_district(raw["district"])
        records.append(
            NK48Record(
                source_key="nk48",
                row_number=row_number,
                row_id=raw["id"].strip(),
                entity_code=_entity_code(raw),
                name=clean_text(raw["hospital_name"]),
                district_raw=raw["district"],
                district=district,
                district_reason=reason,
                directorate_raw=clean_text(raw["directorate"]),
                level_raw=clean_text(raw["level"]),
                level=parse_level(raw["level"]),
                tpa_raw=clean_text(raw["tpa"]),
                tpa=normalize_tpa(raw["tpa"]),
                coordinates=clean_coordinates(raw["latitude"], raw["longitude"]),
                distance_raw=raw["distance"],
                created_on=raw["created_on"].strip(),
                updated_on=raw["updated_on"].strip(),
                raw=raw,
            )
        )
    return records


def parse_speciality(path: Path) -> list[SpecialityRecord]:
    records = []
    for row_number, raw in _read_rows(path, SPECIALITY_COLUMNS):
        district, reason = normalize_district(raw["district"])
        records.append(
            SpecialityRecord(
                source_key="speciality",
                row_number=row_number,
                row_id=raw["id"].strip(),
                s_no_raw=raw["s_no"].strip(),
                entity_code=_entity_code(raw),
                name=clean_text(raw["hospital_name"]),
                district_raw=raw["district"],
                district=district,
                district_reason=reason,
                tpa_raw=clean_text(raw["tpa"]),
                tpa=normalize_tpa(raw["tpa"]),
                subentities_raw=clean_text(raw["subentities"]),
                single_multi_raw=clean_text(raw["single_multi"]),
                pvt_govt_raw=clean_text(raw["pvt_govt"]),
                directorate_raw=clean_text(raw["directrate"]),
                edc_raw=clean_text(raw["edc"]),
                edc_date_raw=clean_text(raw["edc_date"]),
                year_raw=clean_text(raw["year"]),
                year=parse_year(raw["year"]),
                created_on=raw["created_on"].strip(),
                updated_on=raw["updated_on"].strip(),
                raw=raw,
            )
        )
    return records


def _flag_value(raw: str) -> bool | None:
    text = raw.strip().casefold()
    if text == "true":
        return True
    if text == "false":
        return False
    return None


def parse_tpa(path: Path) -> list[TpaRecord]:
    records = []
    for row_number, raw in _read_rows(path, TPA_COLUMNS):
        district, reason = normalize_district(raw["district"])
        address = _nonblank(raw["address"])
        pincode, pincode_reason = pincode_from_address(address)
        records.append(
            TpaRecord(
                source_key="tpa",
                row_number=row_number,
                s_no_raw=raw["s_no"].strip(),
                entity_code=_entity_code(raw),
                name=clean_text(raw["hospital_name"]),
                address=address,
                pincode=pincode,
                pincode_reason=pincode_reason,
                district_raw=raw["district"],
                district=district,
                district_reason=reason,
                tpa_raw=clean_text(raw["tpa"]),
                tpa=normalize_tpa(raw["tpa"]),
                subentities_raw=clean_text(raw["subentities"]),
                single_multi_raw=clean_text(raw["single_multi"]),
                pvt_govt_raw=clean_text(raw["pvt_govt"]),
                directorate_raw=clean_text(raw["directrate"]),
                edc_raw=clean_text(raw["edc"]),
                edc_date_raw=clean_text(raw["edc_date"]),
                year_raw=clean_text(raw["year"]),
                year=parse_year(raw["year"]),
                grade_raw=clean_text(raw["grade"]),
                flags={flag: _flag_value(raw[flag]) for flag in TPA_FLAG_COLUMNS},
                raw=raw,
            )
        )
    return records


# ---------------------------------------------------------------------------
# Manifest and source records
# ---------------------------------------------------------------------------


def load_manifest_entries(raw_dir: Path) -> dict[str, dict[str, Any]]:
    manifest = json.loads((raw_dir / MANIFEST_FILENAME).read_text(encoding="utf-8"))
    return {entry["filename"]: entry for entry in manifest["files"]}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


_CSV_FILES = {
    "nk48": ("nk48-hospitals-2026-12-19.csv", NK48_SOURCE_ID, "scheme_directory"),
    "speciality": ("speciality-wise-hospitals-2026-12-19.csv", SPECIALITY_SOURCE_ID,
                   "scheme_directory"),
    "tpa": ("tpa-hospitals-2026-12-19.csv", TPA_SOURCE_ID, "scheme_directory"),
}
_SOURCE_NAMES = {
    NK48_SOURCE_ID: "CMCHIS NK-48 hospital directory export (CSV)",
    SPECIALITY_SOURCE_ID: "CMCHIS speciality-wise hospital list (CSV)",
    TPA_SOURCE_ID: "CMCHIS empanelment master with TPA specialty flags (CSV)",
}


def build_source_records(raw_dir: Path) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Return schema ``source`` objects after verifying hash and manifest counts."""
    entries = load_manifest_entries(raw_dir)
    sources = []
    retrieved: dict[str, str] = {}
    for filename, source_id, source_kind in _CSV_FILES.values():
        entry = entries[filename]
        if entry["source_id"] != source_id:
            raise ValueError(f"manifest source_id mismatch for {filename}")
        actual = sha256_file(raw_dir / filename)
        if actual != entry["sha256"]:
            raise ValueError(f"sha256 mismatch for {filename}")
        retrieved[source_id] = f"{entry['retrieved_at']}T00:00:00Z"
        sources.append(
            {
                "source_id": source_id,
                "source_name": _SOURCE_NAMES[source_id],
                "filename": filename,
                "source_url": entry["source_url"],
                "sha256": entry["sha256"],
                "source_data_date": None,
                "source_data_period": entry["source_data_period"],
                "retrieved_at": retrieved[source_id],
                "access_terms": None,
                "source_kind": source_kind,
            }
        )
    return sources, retrieved


# ---------------------------------------------------------------------------
# Identity
# ---------------------------------------------------------------------------


def pair_conflict(a: Record, b: Record) -> str | None:
    """Return the first conflict between two rows sharing an entity_code, else None.

    Address/pincode is compared only when both rows carry a pincode. In the current inputs only
    TPA rows carry addresses and each entity_code appears once there, so this check is not
    exercised for any merge. The merge therefore rests on name and district agreement.
    """
    if a.district is None or b.district is None:
        return "district_unmapped"
    if a.district != b.district:
        return "district_mismatch"
    if name_key(a.name) != name_key(b.name):
        return "name_mismatch"
    pin_a = getattr(a, "pincode", None)
    pin_b = getattr(b, "pincode", None)
    if pin_a and pin_b and pin_a != pin_b:
        return "pincode_mismatch"
    return None


def partition_identity(records: list[Record]) -> tuple[list[list[Record]], list[str]]:
    """Greedy clique partition: a row joins a group only if consistent with every member."""
    groups: list[list[Record]] = []
    attempted_conflicts: list[str] = []
    for record in records:
        for group in groups:
            conflicts = [pair_conflict(record, member) for member in group]
            failing = [c for c in conflicts if c]
            if not failing:
                group.append(record)
                break
            attempted_conflicts.append(failing[0])
        else:
            groups.append([record])
    return groups, attempted_conflicts


# ---------------------------------------------------------------------------
# Evidence
# ---------------------------------------------------------------------------


class EvidenceBook:
    """Collects one evidence row per source row per field group."""

    def __init__(self, retrieved: dict[str, str]) -> None:
        self._retrieved = retrieved
        self.rows: list[dict[str, Any]] = []
        self.ids: dict[tuple[str, int], dict[str, str]] = {}

    def add(
        self,
        record: Record,
        group: str,
        source_field: str,
        claim: str,
        notes: str | None = None,
    ) -> str:
        source_id = SOURCE_KEYS[record.source_key]
        evidence_id = (
            f"ev-{EVIDENCE_PREFIX[record.source_key]}-{record.row_number:05d}-{group}"
        )
        self.rows.append(
            {
                "evidence_id": evidence_id,
                "source_id": source_id,
                "source_record_id": f"{record.entity_code}:{record.row_number}",
                "source_row_number": record.row_number,
                "source_page_number": None,
                "source_field": source_field,
                "claim": clean_text(claim)[:1000],
                "source_data_date": None,
                "retrieved_at": self._retrieved[source_id],
                "verified_at": None,
                "verification": "documented",
                "notes": notes,
            }
        )
        self.ids.setdefault((record.source_key, record.row_number), {})[group] = evidence_id
        return evidence_id

    def group_id(self, record: Record, group: str) -> str | None:
        return self.ids.get((record.source_key, record.row_number), {}).get(group)


def _district_claim(record: Record) -> str:
    if record.district is not None:
        return f"district='{record.district_raw}' maps to '{record.district}'"
    return f"district='{record.district_raw}' not mapped ({record.district_reason})"


def _register_evidence(book: EvidenceBook, record: Record) -> None:
    if isinstance(record, NK48Record):
        book.add(record, "identity", "entity_code,hospital_name",
                 f"entity_code={record.entity_code}; hospital_name='{record.name}'")
        book.add(record, "district", "district", _district_claim(record))
        book.add(record, "classification", "directorate",
                 f"directorate='{record.directorate_raw}'")
        book.add(record, "designation", "level,tpa",
                 f"level='{record.level_raw}'; tpa='{record.tpa_raw}'")
        cr = record.coordinates
        if cr.accepted:
            assert cr.coordinate is not None
            coord_claim = (
                f"latitude='{cr.lat_raw}'; longitude='{cr.lon_raw}'; accepted as "
                f"lat {cr.coordinate.lat} lon {cr.coordinate.lon} ({cr.reason})"
            )
            coord_notes = None
        else:
            coord_claim = (
                f"latitude='{cr.lat_raw}'; longitude='{cr.lon_raw}'; rejected: {cr.reason}"
            )
            coord_notes = "coordinate rejected; no coordinate assigned from this row"
        book.add(record, "coordinates", "latitude,longitude", coord_claim, coord_notes)
        book.add(record, "record_metadata", "id,created_on,updated_on,distance",
                 f"id='{record.row_id}'; created_on='{record.created_on}'; "
                 f"updated_on='{record.updated_on}'; distance='{record.distance_raw}' "
                 "(scheme record metadata; not accident distance)")
    elif isinstance(record, SpecialityRecord):
        book.add(record, "identity", "entity_code,hospital_name",
                 f"entity_code={record.entity_code}; hospital_name='{record.name}'")
        book.add(record, "district", "district", _district_claim(record))
        book.add(record, "classification",
                 "subentities,single_multi,pvt_govt,directrate",
                 f"subentities='{record.subentities_raw}'; single_multi="
                 f"'{record.single_multi_raw}'; pvt_govt='{record.pvt_govt_raw}'; "
                 f"directrate='{record.directorate_raw}'")
        book.add(record, "designation", "tpa,edc,edc_date,year",
                 f"tpa='{record.tpa_raw}'; edc='{record.edc_raw}'; "
                 f"edc_date='{record.edc_date_raw}'; year='{record.year_raw}'")
        book.add(record, "record_metadata", "id,s_no,created_on,updated_on",
                 f"id='{record.row_id}'; s_no='{record.s_no_raw}'; "
                 f"created_on='{record.created_on}'; updated_on='{record.updated_on}'")
    else:
        assert isinstance(record, TpaRecord)
        book.add(record, "identity", "entity_code,hospital_name",
                 f"entity_code={record.entity_code}; hospital_name='{record.name}'")
        if record.address is not None:
            pin = record.pincode or f"none ({record.pincode_reason})"
            book.add(record, "address", "address",
                     f"address='{record.address}'; pincode={pin}")
        book.add(record, "district", "district", _district_claim(record))
        book.add(record, "classification",
                 "subentities,single_multi,pvt_govt,directrate",
                 f"subentities='{record.subentities_raw}'; single_multi="
                 f"'{record.single_multi_raw}'; pvt_govt='{record.pvt_govt_raw}'; "
                 f"directrate='{record.directorate_raw}'")
        book.add(record, "designation", "tpa,grade,edc,edc_date,year",
                 f"tpa='{record.tpa_raw}'; grade='{record.grade_raw}'; "
                 f"edc='{record.edc_raw}'; edc_date='{record.edc_date_raw}'; "
                 f"year='{record.year_raw}'")
        true_flags = [flag for flag, value in record.flags.items() if value]
        book.add(record, "specialty_flags", ",".join(TPA_FLAG_COLUMNS),
                 f"{len(true_flags)} of {len(TPA_FLAG_COLUMNS)} scheme flags listed true: "
                 f"{', '.join(true_flags) or 'none'}; the rest listed false. "
                 f"{_SPECIALTY_LISTING_NOTE}.")
        book.add(record, "record_metadata", "s_no", f"s_no='{record.s_no_raw}'")


# ---------------------------------------------------------------------------
# Hospitals
# ---------------------------------------------------------------------------

_RECORD_ORDER = {"nk48": 0, "speciality": 1, "tpa": 2}
_ALWAYS_MISSING = (
    "taluk", "city", "locality", "district_code", "entrance_coordinates",
    "system_of_medicine", "registration_status", "registration_applied_date",
    "operational_status", "contacts", "emergency_phone", "total_beds", "icu_beds_total",
    "nicu_beds_total", "picu_beds_total", "operation_theatre_count", "hospital_schedule",
    "capabilities",
)


def _hospital_id(code: str, index: int | None) -> str:
    base = f"cmchis-{code.lower()}"
    return base if index is None else f"{base}-{index}"


def _build_hospital(
    hospital_id: str,
    records: list[Record],
    book: EvidenceBook,
    identity_status: str,
) -> dict[str, Any]:
    records = sorted(records, key=lambda r: (_RECORD_ORDER[r.source_key], r.row_number))
    nk = [r for r in records if isinstance(r, NK48Record)]
    sp = [r for r in records if isinstance(r, SpecialityRecord)]
    tp = [r for r in records if isinstance(r, TpaRecord)]
    name = records[0].name
    alternates: list[str] = []
    for record in records[1:]:
        if record.name and record.name != name and record.name not in alternates:
            alternates.append(record.name)

    conflicts: list[str] = []
    evidence_ids: list[str] = []
    field_evidence: list[dict[str, Any]] = []

    def collect(ids: list[str | None]) -> list[str]:
        found = [i for i in ids if i]
        evidence_ids.extend(found)
        return list(dict.fromkeys(found))

    # District
    districts = {r.district for r in records if r.district is not None}
    district = next(iter(districts)) if len(districts) == 1 else None
    if len(districts) > 1:
        conflicts.append("district")
    district_ids = collect([book.group_id(r, "district") for r in records])
    field_evidence.append(_field("/district", district_ids, district, conflicts, "district"))

    # Coordinates (NK-48 only)
    coords = {
        (r.coordinates.coordinate.lat, r.coordinates.coordinate.lon): r.coordinates.coordinate
        for r in nk
        if r.coordinates.coordinate is not None
    }
    coordinate: dict[str, float] | None = None
    if len(coords) == 1:
        only = next(iter(coords.values()))
        coordinate = {"lat": only.lat, "lon": only.lon}
    elif len(coords) > 1:
        conflicts.append("coordinates")
    coordinate_ids = collect([book.group_id(r, "coordinates") for r in nk])
    field_evidence.append(
        _field("/coordinates", coordinate_ids,
               coordinate if coordinate else None, conflicts, "coordinates")
    )

    # Address and pincode (TPA only)
    address = next((r.address for r in tp if r.address), None)
    pincode = next((r.pincode for r in tp if r.pincode), None)
    address_ids = collect([book.group_id(r, "address") for r in tp])
    if address is not None:
        field_evidence.append(_field("/address", address_ids, address, conflicts, "address"))
        field_evidence.append(_field("/pincode", address_ids, pincode, conflicts, "pincode"))

    # Ownership from directorate
    owners = {ownership_from_directorate(r.directorate_raw) for r in records} - {"unknown"}
    ownership = next(iter(owners)) if len(owners) == 1 else "unknown"
    if len(owners) > 1:
        conflicts.append("ownership")
    owner_ids = collect([book.group_id(r, "classification") for r in records])
    field_evidence.append(_field("/ownership", owner_ids, ownership, conflicts, "ownership"))

    # Facility type (only when stated in the source)
    classified = [r for r in sp + tp if r.subentities_raw]
    facility_values = {facility_type_from_subentity(r.subentities_raw) for r in classified}
    known_facility = facility_values - {"unknown"}
    facility_type = next(iter(known_facility)) if len(known_facility) == 1 else "unknown"
    if len(known_facility) > 1:
        conflicts.append("facility_type")
    facility_raw = next((r.subentities_raw for r in classified), None)
    facility_ids = collect([book.group_id(r, "classification") for r in sp + tp])
    field_evidence.append(
        _field("/facility_type", facility_ids,
               facility_type if facility_type != "unknown" else None,
               conflicts, "facility_type")
    )

    # Speciality type (single/multi)
    spec_values = {speciality_type_from_single_multi(r.single_multi_raw) for r in sp + tp}
    known_spec = spec_values - {"unknown"}
    speciality_type = next(iter(known_spec)) if len(known_spec) == 1 else "unknown"
    if len(known_spec) > 1:
        conflicts.append("speciality_type")
    spec_ids = collect([book.group_id(r, "classification") for r in sp + tp])
    field_evidence.append(
        _field("/speciality_type", spec_ids,
               speciality_type if speciality_type != "unknown" else None,
               conflicts, "speciality_type")
    )

    # Designations
    designations: list[dict[str, Any]] = []
    for r in nk:
        designations.append(
            {
                "scheme": "NK-48",
                "level": r.level,
                "status": "listed" if r.level is not None else "unknown",
                "grade": None,
                "tpa": r.tpa,
                "directorate": r.directorate_raw or None,
                "edc_raw": None,
                "edc_date_raw": None,
                "source_year": None,
                "evidence_ids": collect([book.group_id(r, "designation")]),
            }
        )
    for r in sp:
        designations.append(
            {
                "scheme": "CMCHIS",
                "level": None,
                "status": "listed",
                "grade": None,
                "tpa": r.tpa,
                "directorate": r.directorate_raw or None,
                "edc_raw": r.edc_raw or None,
                "edc_date_raw": r.edc_date_raw or None,
                "source_year": r.year,
                "evidence_ids": collect([book.group_id(r, "designation")]),
            }
        )
    for r in tp:
        designations.append(
            {
                "scheme": "CMCHIS",
                "level": None,
                "status": "listed",
                "grade": r.grade_raw or None,
                "tpa": r.tpa,
                "directorate": r.directorate_raw or None,
                "edc_raw": r.edc_raw or None,
                "edc_date_raw": r.edc_date_raw or None,
                "source_year": r.year,
                "evidence_ids": collect([book.group_id(r, "designation")]),
            }
        )

    # Scheme specialties (TPA flags, true or false; false = not listed in this source)
    scheme_specialties: list[dict[str, Any]] = []
    for r in tp:
        flag_id = book.group_id(r, "specialty_flags")
        for flag, value in r.flags.items():
            scheme_specialties.append(
                {
                    "source_id": TPA_SOURCE_ID,
                    "source_flag": flag,
                    "listed": value,
                    "evidence_ids": collect([flag_id]),
                }
            )

    # External identifiers
    external_ids: list[dict[str, Any]] = [
        {
            "namespace": "cmchis_entity_code",
            "value": records[0].entity_code,
            "evidence_ids": collect([book.group_id(r, "identity") for r in records]),
        }
    ]
    for r in nk:
        if r.row_id:
            external_ids.append({"namespace": "nk48_row_id", "value": r.row_id,
                                 "evidence_ids": collect([book.group_id(r, "record_metadata")])})
    for r in sp:
        if r.row_id:
            external_ids.append({"namespace": "cmchis_speciality_row_id", "value": r.row_id,
                                 "evidence_ids": collect([book.group_id(r, "record_metadata")])})
    for r in tp:
        if r.s_no_raw:
            external_ids.append({"namespace": "cmchis_tpa_s_no", "value": r.s_no_raw,
                                 "evidence_ids": collect([book.group_id(r, "record_metadata")])})

    name_ids = collect([book.group_id(r, "identity") for r in records])
    field_evidence.insert(0, _field("/name", name_ids, name, conflicts, "name"))

    missing = [
        field_name
        for field_name, present in (
            ("district", district is not None),
            ("coordinates", coordinate is not None),
            ("address", address is not None),
            ("pincode", pincode is not None),
            ("ownership", ownership != "unknown"),
            ("facility_type", facility_type != "unknown"),
            ("speciality_type", speciality_type != "unknown"),
        )
        if not present
    ] + list(_ALWAYS_MISSING)

    return {
        "hospital_id": hospital_id,
        "name": {"en": name, "ta": None},
        "alternate_names": alternates,
        "external_ids": external_ids,
        "state": "Tamil Nadu",
        "district": district,
        "district_code": None,
        "taluk": None,
        "city": None,
        "locality": None,
        "address": address,
        "pincode": pincode,
        "coordinates": coordinate,
        "entrance_coordinates": None,
        "coordinate_source": NK48_SOURCE_ID if coordinate is not None else None,
        "coordinates_verified": False,
        "entrance_coordinates_verified": False,
        "coordinate_accuracy_m": None,
        "ownership": ownership,
        "facility_type": facility_type,
        "facility_type_raw": facility_raw,
        "speciality_type": speciality_type,
        "system_of_medicine": "unknown",
        "system_of_medicine_raw": None,
        "registration_status": "unknown",
        "registration_applied_date": None,
        "operational_status": "unknown",
        "contacts": [],
        "emergency_phone": None,
        "phone_verified": False,
        "total_beds": None,
        "icu_beds_total": None,
        "nicu_beds_total": None,
        "picu_beds_total": None,
        "operation_theatre_count": None,
        "hospital_schedule": None,
        "capabilities": [],
        "scheme_specialties": scheme_specialties,
        "designations": designations,
        "associated_blood_centre_ids": [],
        "availability": [],
        "evidence_ids": list(dict.fromkeys(evidence_ids)),
        "field_evidence": field_evidence,
        "identity_match_status": identity_status,
        "conflicting_fields": sorted(set(conflicts)),
        "missing_fields": list(dict.fromkeys(missing)),
        "last_verified_at": None,
        "synthetic": False,
    }


def _field(
    path: str,
    evidence_ids: list[str],
    value: Any,
    conflicts: list[str],
    conflict_name: str,
) -> dict[str, Any]:
    if conflict_name in conflicts:
        status = "conflicting"
    elif value is None or value == "unknown":
        status = "unknown"
    else:
        status = "documented"
    return {"field_path": path, "evidence_ids": evidence_ids, "status": status}


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CsvReleaseParts:
    sources: list[dict[str, Any]]
    evidence: list[dict[str, Any]]
    hospitals: list[dict[str, Any]]
    identity_review: list[dict[str, Any]]
    excluded_rows: list[dict[str, Any]]
    stats: dict[str, Any]


def build_csv_parts(raw_dir: Path = RAW_DIR) -> CsvReleaseParts:
    """Parse, verify and assemble the NK-48, speciality and TPA records. Reads only."""
    sources, retrieved = build_source_records(raw_dir)
    nk_records = parse_nk48(raw_dir / _CSV_FILES["nk48"][0])
    sp_records = parse_speciality(raw_dir / _CSV_FILES["speciality"][0])
    tp_records = parse_tpa(raw_dir / _CSV_FILES["tpa"][0])
    for label, records in (("nk48", nk_records), ("speciality", sp_records), ("tpa", tp_records)):
        if len(records) != ROW_COUNTS[label]:
            raise ValueError(f"{label}: expected {ROW_COUNTS[label]} rows, got {len(records)}")

    excluded_rows: list[dict[str, Any]] = []
    all_records: list[Record] = []
    for record in [*nk_records, *sp_records, *tp_records]:
        if VALID_ENTITY_CODE.fullmatch(record.entity_code):
            all_records.append(record)
        else:
            excluded_rows.append(
                {
                    "source_id": SOURCE_KEYS[record.source_key],
                    "source_row_number": record.row_number,
                    "entity_code_raw": record.raw["entity_code"],
                    "hospital_name": record.name,
                    "reason": "invalid_entity_code",
                }
            )

    book = EvidenceBook(retrieved)
    for record in all_records:
        _register_evidence(book, record)

    by_code: dict[str, list[Record]] = {}
    for record in all_records:
        by_code.setdefault(record.entity_code, []).append(record)

    hospitals: list[dict[str, Any]] = []
    identity_review: list[dict[str, Any]] = []
    identity_counts = {"single_record": 0, "merged": 0, "separate": 0}
    for code, records in by_code.items():
        groups, conflicts = partition_identity(records)
        if len(records) == 1:
            identity_counts["single_record"] += 1
        elif len(groups) == 1:
            identity_counts["merged"] += 1
        else:
            identity_counts["separate"] += 1
        multiple = len(groups) > 1
        hospital_ids = [_hospital_id(code, i + 1 if multiple else None)
                        for i in range(len(groups))]
        for group, hospital_id in zip(groups, hospital_ids, strict=True):
            status = "review_required" if multiple else "resolved"
            hospitals.append(_build_hospital(hospital_id, group, book, status))
        if multiple:
            second = groups[1][0]
            reasons = ", ".join(sorted(set(conflicts)))
            identity_review.append(
                {
                    "review_id": f"idrev-{code.lower()}",
                    "source_id": SOURCE_KEYS[second.source_key],
                    "source_record_id": f"{second.entity_code}:{second.row_number}",
                    "candidate_hospital_ids": hospital_ids,
                    "reason": (
                        f"entity_code {code} appears on {len(records)} source rows that are not "
                        f"consistent on normalized name/district/pincode ({reasons}); kept as "
                        f"{len(groups)} separate records pending review"
                    ),
                    "status": "pending",
                }
            )

    stats = {
        "rows": dict(ROW_COUNTS),
        "excluded_rows": len(excluded_rows),
        "entity_codes_valid": len(by_code),
        "entity_codes_raw_distinct": len(
            {r.raw["entity_code"] for r in [*nk_records, *sp_records, *tp_records]}
        ),
        "identity": {**identity_counts, "review_entries": len(identity_review)},
        "hospitals": len(hospitals),
        "evidence_rows": len(book.rows),
        "scheme_specialty_records": sum(len(h["scheme_specialties"]) for h in hospitals),
        "coordinates": _coordinate_stats(nk_records),
        "district_unmapped": dict(
            sorted(
                _count_reasons(
                    r.district_reason for r in all_records if r.district_reason
                ).items()
            )
        ),
    }
    return CsvReleaseParts(
        sources, book.rows, hospitals, identity_review, excluded_rows, stats
    )


def _count_reasons(reasons: Iterable[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for reason in reasons:
        counts[reason] = counts.get(reason, 0) + 1
    return counts


def _coordinate_stats(nk_records: list[NK48Record]) -> dict[str, Any]:
    accepted = sum(1 for r in nk_records if r.coordinates.accepted)
    cleaned = sum(1 for r in nk_records if r.coordinates.reason == "accepted_after_cleanup")
    rejected = _count_reasons(
        r.coordinates.reason for r in nk_records if not r.coordinates.accepted
    )
    return {
        "accepted": accepted,
        "accepted_after_cleanup": cleaned,
        "rejected": len(nk_records) - accepted,
        "rejected_by_reason": dict(sorted(rejected.items())),
    }
