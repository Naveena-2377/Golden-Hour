"""Link clinical-establishment registry records to CSV hospitals (statewide-001 release).

Decision per registry record (data contract sections 2, 3 and 6):
- ``matched``: exactly one compatible CSV hospital has the same normalized name and the same
  district (district read from the address text), and any PIN present on both sides agrees.
  The record becomes an evidence-backed registration/system/type claim on that hospital. It is
  not a new hospital.
- ``ambiguous``: several compatible CSV hospitals, or the only candidate is still under identity
  review. Nothing is merged. An identity review entry lists the candidates and the registry
  record is kept as an unlinked facility.
- ``unmatched``: no CSV hospital qualifies (no name/district candidate, PIN conflict, blank name,
  or district not resolvable). The record is kept as a registry facility that is never a clinical
  referral target.

Registry contact fields are not read by ``pdf_registry`` and are never copied here.
Registry-only facilities are not hospitals: the JSON schema has no field for them, so they live
in the SQLite release only.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from data_v2.csv_sources import name_key
from data_v2.districts import DISTRICT_SPELLINGS
from data_v2.pdf_registry import RegistryRecord

TN_PINCODE_RANGE = (600000, 643999)
INSPECTION_TO_REGISTRATION = {"verified": "verified", "pending": "pending", "rejected": "rejected"}
SYSTEM_TO_SCHEMA = {"allopathic": "allopathic", "ayush": "ayush"}
HOSPITAL_FAMILY = frozenset(
    {
        "hospital",
        "medical_college_hospital",
        "district_hospital",
        "sub_district_hospital",
        "phc",
        "uphc",
        "chc",
        "nursing_home",
        "maternity_home",
        "specialty_hospital",
    }
)
_PIN_SPACED = re.compile(r"(?<!\d)(\d{3})\s?(\d{3})(?!\d)")


def _fold(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.sub(r"[\W_]+", " ", folded).split())


# Registry-only spellings seen in the printed addresses (PDF text is noisy). Canonical names only.
REGISTRY_ALIASES: dict[str, tuple[str, ...]] = {
    "Chengalpattu": ("Chengalpet", "Chengalpatu"),
    "Kancheepuram": ("Kanchipuram", "Kancheepuram"),
    "Kanyakumari": ("Kanniyakumari", "Kanniakumari", "Kanyakumari"),
    "Mayiladuthurai": ("Mayiladurai", "Mayiladuturai", "Maiyladuthurai"),
    "Nagapattinam": ("Nagappattinam",),
    "Pudukkottai": ("Pudukottai", "Pudukkotai"),
    "Ramanathapuram": ("Ramnad",),
    "The Nilgiris": ("Nilgiris", "Nilgiri"),
    "Thanjavur": ("Tanjore", "Tanjavur"),
    "Thoothukudi": ("Tuticorin", "Thoothukkudi"),
    "Tiruchirappalli": ("Trichy", "Tiruchi", "Tiruchirapalli"),
    "Tiruppur": ("Tirupur", "Thiruppur"),
    "Tiruvallur": ("Thiruvallur",),
    "Tiruvannamalai": ("Thiruvannamalai",),
    "Tiruvarur": ("Thiruvarur",),
    "Tirupathur": ("Thirupathur",),
    "Villupuram": ("Viluppuram",),
    "Virudhunagar": ("Virudunagar",),
    "Kallakurichi": ("Kallakkurichi",),
    "Sivaganga": ("Sivagangai",),
}


def _fold(text: str) -> str:
    folded = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.sub(r"[\W_]+", " ", folded).split())


def _squash(text: str) -> str:
    return _fold(text).replace(" ", "")


_DISTRICT_PHRASES: dict[str, str] = {}  # folded phrase (spaces kept) -> canonical
_DISTRICT_SQUASHED: dict[str, str] = {}  # same keys with spaces removed
for _canonical, _spellings in DISTRICT_SPELLINGS.items():
    for _spelling in (_canonical, *_spellings, *REGISTRY_ALIASES.get(_canonical, ())):
        _DISTRICT_PHRASES.setdefault(_fold(_spelling), _canonical)
        _DISTRICT_SQUASHED.setdefault(_squash(_spelling), _canonical)


def registry_district(address: str) -> tuple[str | None, str]:
    """District from the address text. Never guesses.

    1. A comma-separated segment equal to a district name (spaces ignored, so ``Chengalp attu``
       resolves) decides, if exactly one district appears.
    2. A phrase followed by the word ``District`` decides, if exactly one does.
    3. Otherwise a unique district phrase anywhere in the address.
    """
    if not address or not address.strip():
        return None, "no_address"
    segment_hits = {
        _DISTRICT_SQUASHED[seg]
        for seg in (_squash(part) for part in address.split(","))
        if seg in _DISTRICT_SQUASHED
    }
    if len(segment_hits) == 1:
        return segment_hits.pop(), "comma_segment"
    if len(segment_hits) > 1:
        return None, "ambiguous_segments"
    padded = f" {_fold(address)} "
    explicit = {canon for phrase, canon in _DISTRICT_PHRASES.items()
                if f" {phrase} district " in padded}
    if len(explicit) == 1:
        return explicit.pop(), "district_word"
    token_hits = {canon for phrase, canon in _DISTRICT_PHRASES.items() if f" {phrase} " in padded}
    if len(token_hits) == 1:
        return token_hits.pop(), "token_match"
    if not token_hits:
        return None, "no_district_name"
    return None, "ambiguous_tokens"


def registry_pincode(address: str) -> tuple[str | None, str]:
    """Tamil Nadu PIN, accepting the printed ``607 001`` spacing. Unique values only."""
    if not address:
        return None, "no_address"
    found = set()
    for head, tail in _PIN_SPACED.findall(address):
        value = int(head + tail)
        if TN_PINCODE_RANGE[0] <= value <= TN_PINCODE_RANGE[1]:
            found.add(value)
    if not found:
        return None, "no_pincode"
    if len(found) > 1:
        return None, "ambiguous_pincode"
    return str(found.pop()), "accepted"


def facility_type_from_registry(type_text: str, specify_text: str) -> str:
    """Map the registry 'Type of Establishment' pair to the contract facility vocabulary."""
    kind = _fold(type_text)
    spec = _fold(specify_text)
    if kind == "hospital":
        if "maternity" in spec:
            return "maternity_home"
        if "nursing home" in spec:
            return "nursing_home"
        return "hospital"
    if kind == "clinic":
        return "clinic"
    if kind == "centre":
        if "primary health" in spec:
            return "phc"
        if "community health centre" in spec:
            return "chc"
        if "urban health" in spec:
            return "uphc"
        if any(word in spec for word in ("diagnos", "radiograph", "scan")):
            return "diagnostic_centre"
        if "lab" in spec:
            return "laboratory"
        return "other"
    return "unknown"


def _iso_date(ddmmyyyy: str | None) -> str | None:
    if not ddmmyyyy:
        return None
    try:
        return datetime.strptime(ddmmyyyy, "%d-%m-%Y").date().isoformat()
    except ValueError:
        return None


def registry_evidence_id(record: RegistryRecord) -> str:
    return f"ev-reg-p{record.part}-s{record.serial:05d}"


def registry_evidence_row(record: RegistryRecord, source_id: str, retrieved_at: str) -> dict[str, Any]:
    entry = record.entries[0] if record.entries else None
    type_text = entry.type_text if entry else ""
    specify = entry.specify_text if entry else ""
    beds = entry.beds if entry else None
    applied = entry.applied_date if entry else None
    claim = (
        f"registry part {record.part} page {record.page} serial {record.serial}: "
        f"name='{record.name}'; inspection='{record.inspection_status or ''}'; "
        f"type='{type_text}'; specify='{specify}'; sector='{record.sector}'; "
        f"system='{record.system_of_medicine}'; beds='{'' if beds is None else beds}'; "
        f"applied='{applied or ''}'; address='{record.address}'"
    )
    return {
        "evidence_id": registry_evidence_id(record),
        "source_id": source_id,
        "source_record_id": record.record_id,
        "source_row_number": None,
        "source_page_number": record.page,
        "source_field": "registry_row",
        "claim": claim[:1000],
        "source_data_date": None,
        "retrieved_at": retrieved_at,
        "verified_at": None,
        "verification": "documented",
        "notes": "PDF extraction; row boundary may be off by one line, so address is least certain",
    }


@dataclass
class RegistryLink:
    infos: list[dict[str, Any]]  # one per registry record, sorted by record_id
    matches: dict[str, list[dict[str, Any]]]  # hospital_id -> matched infos
    facilities: list[dict[str, Any]]  # unmatched and ambiguous records
    review_entries: list[dict[str, Any]]
    evidence_rows: list[dict[str, Any]]
    stats: dict[str, Any] = field(default_factory=dict)


def _build_hospital_index(hospitals: list[dict[str, Any]]) -> dict[tuple[str, str], list[dict]]:
    index: dict[tuple[str, str], list[dict]] = {}
    for hospital in hospitals:
        district = hospital["district"]
        if district is None:
            continue
        keys = {name_key(hospital["name"]["en"])}
        keys.update(name_key(alt) for alt in hospital["alternate_names"])
        for key in keys:
            if key:
                index.setdefault((key, district), []).append(hospital)
    for pool in index.values():
        pool.sort(key=lambda h: h["hospital_id"])
    return index


def link_registry(
    hospitals: list[dict[str, Any]],
    records: list[RegistryRecord],
    source_for_part: dict[int, str],
    retrieved_for_source: dict[str, str],
) -> RegistryLink:
    index = _build_hospital_index(hospitals)
    infos: list[dict[str, Any]] = []
    matches: dict[str, list[dict[str, Any]]] = {}
    facilities: list[dict[str, Any]] = []
    reviews: list[dict[str, Any]] = []
    evidence_rows: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    unmatched_reasons: Counter[str] = Counter()

    for record in sorted(records, key=lambda r: r.record_id):
        source_id = source_for_part[record.part]
        entry = record.entries[0] if record.entries else None
        type_text = entry.type_text if entry else ""
        specify = entry.specify_text if entry else ""
        beds = entry.beds if entry else None
        applied_raw = entry.applied_date if entry else None
        district, district_reason = registry_district(record.address)
        pincode, pincode_reason = registry_pincode(record.address)
        key = name_key(record.name)
        hospital_ids: list[str] = []
        if not key:
            reason = "blank_name" if not record.name.strip() else "no_comparable_name"
            status = "unmatched"
        elif district is None:
            status, reason = "unmatched", f"district_not_resolved:{district_reason}"
        else:
            pool = index.get((key, district), [])
            if not pool:
                status, reason = "unmatched", "no_csv_name_district_match"
            else:
                compatible = [h for h in pool if not (h["pincode"] and pincode and h["pincode"] != pincode)]
                if not compatible:
                    status, reason = "unmatched", "pincode_conflict"
                elif len(compatible) == 1 and compatible[0]["identity_match_status"] == "resolved":
                    status, reason = "matched", "name_district_pincode_agree"
                    hospital_ids = [compatible[0]["hospital_id"]]
                else:
                    status = "ambiguous"
                    reason = (
                        f"{len(compatible)} compatible CSV candidates"
                        if len(compatible) > 1
                        else "single candidate still under identity review"
                    )
                    hospital_ids = [h["hospital_id"] for h in compatible]
        counts[status] += 1
        if status == "unmatched":
            unmatched_reasons[reason.split(":")[0]] += 1

        registration = INSPECTION_TO_REGISTRATION.get(
            (record.inspection_status or "").casefold(), "unknown"
        )
        facility_type = facility_type_from_registry(type_text, specify)
        info: dict[str, Any] = {
            "record_id": record.record_id,
            "part": record.part,
            "page": record.page,
            "serial": record.serial,
            "source_id": source_id,
            "name": record.name,
            "name_key": key,
            "inspection_raw": record.inspection_status,
            "registration_status": registration,
            "address": record.address,
            "district": district,
            "district_reason": district_reason,
            "pincode": pincode,
            "pincode_reason": pincode_reason,
            "sector": record.sector,
            "system_raw": record.system_of_medicine,
            "system": SYSTEM_TO_SCHEMA.get(record.system_of_medicine.casefold(), "unknown"),
            "type_text": type_text,
            "specify_text": specify,
            "facility_type": facility_type,
            "beds_reported": beds,
            "applied_date": _iso_date(applied_raw),
            "applied_raw": applied_raw,
            "linkage_status": status,
            "linkage_reason": reason,
            "hospital_ids": sorted(hospital_ids),
            "evidence_id": registry_evidence_id(record),
            "is_hospital": facility_type in HOSPITAL_FAMILY,
        }
        infos.append(info)
        evidence_rows.append(
            registry_evidence_row(record, source_id, retrieved_for_source[source_id])
        )
        if status == "matched":
            matches.setdefault(hospital_ids[0], []).append(info)
            continue
        facilities.append(info)
        if status == "ambiguous":
            reviews.append(
                {
                    "review_id": f"idrev-reg-{record.record_id}",
                    "source_id": source_id,
                    "source_record_id": record.record_id,
                    "candidate_hospital_ids": sorted(hospital_ids),
                    "reason": (
                        f"registry record {record.record_id} matches on normalized name, "
                        f"district {district} and PIN compatibility, but {reason}; not merged"
                    ),
                    "status": "pending",
                }
            )

    stats = {
        "registry_records": len(infos),
        "matched": counts["matched"],
        "ambiguous": counts["ambiguous"],
        "unmatched": counts["unmatched"],
        "unmatched_by_reason": dict(sorted(unmatched_reasons.items())),
        "hospitals_with_registry_claims": len(matches),
        "registry_records_per_matched_hospital_max": max(
            (len(v) for v in matches.values()), default=0
        ),
        "registry_district_unresolved": sum(1 for i in infos if i["district"] is None),
        "registry_pincode_derived": sum(1 for i in infos if i["pincode"] is not None),
        "registry_facility_types": dict(sorted(Counter(i["facility_type"] for i in infos).items())),
        "registry_only_hospital_family": sum(
            1 for i in facilities if i["linkage_status"] == "unmatched" and i["is_hospital"]
        ),
    }
    return RegistryLink(infos, matches, facilities, reviews, evidence_rows, stats)


def _merge_status(values: set[str]) -> str:
    return next(iter(values)) if len(values) == 1 else "conflicting"


def attach_registry_claims(hospital: dict[str, Any], infos: list[dict[str, Any]]) -> None:
    """Add registry claims to a CSV hospital in place. Canonical CSV values are kept unless
    they are unknown; disagreements are recorded as conflicts rather than resolved."""
    evidence_ids = [i["evidence_id"] for i in infos]
    conflicts = set(hospital["conflicting_fields"])
    field_evidence = hospital["field_evidence"]

    statuses = {i["registration_status"] for i in infos}
    hospital["registration_status"] = _merge_status(statuses)
    if hospital["registration_status"] == "conflicting":
        conflicts.add("registration_status")
    field_evidence.append(
        {
            "field_path": "/registration_status",
            "evidence_ids": evidence_ids,
            "status": "conflicting" if "registration_status" in conflicts else "documented",
        }
    )

    systems = {i["system"] for i in infos}
    known_systems = systems - {"unknown"}
    if len(known_systems) == 1:
        hospital["system_of_medicine"] = known_systems.pop()
        hospital["system_of_medicine_raw"] = next(
            i["system_raw"] for i in infos if i["system"] == hospital["system_of_medicine"]
        )
        system_status = "documented"
    elif len(known_systems) > 1:
        hospital["system_of_medicine"] = "unknown"
        conflicts.add("system_of_medicine")
        system_status = "conflicting"
    else:
        system_status = "unknown"
    field_evidence.append(
        {"field_path": "/system_of_medicine", "evidence_ids": evidence_ids, "status": system_status}
    )

    dates = {i["applied_date"] for i in infos if i["applied_date"]}
    if len(dates) == 1:
        hospital["registration_applied_date"] = dates.pop()
        date_status = "documented"
    elif len(dates) > 1:
        hospital["registration_applied_date"] = None
        conflicts.add("registration_applied_date")
        date_status = "conflicting"
    else:
        date_status = "unknown"
    field_evidence.append(
        {"field_path": "/registration_applied_date", "evidence_ids": evidence_ids,
         "status": date_status}
    )

    registry_types = {i["facility_type"] for i in infos} - {"unknown"}
    csv_type = hospital["facility_type"]
    if registry_types:
        if csv_type == "unknown":
            if len(registry_types) == 1:
                hospital["facility_type"] = next(iter(registry_types))
                hospital["facility_type_raw"] = hospital["facility_type_raw"] or " / ".join(
                    dict.fromkeys(f"{i['type_text']} / {i['specify_text']}" for i in infos)
                )
                type_status = "documented"
            else:
                conflicts.add("facility_type")
                type_status = "conflicting"
        else:
            compatible = all(
                t == csv_type or (t in HOSPITAL_FAMILY and csv_type in HOSPITAL_FAMILY)
                for t in registry_types
            )
            if compatible:
                type_status = "documented"
            else:
                conflicts.add("facility_type")
                type_status = "conflicting"
        field_evidence.append(
            {"field_path": "/facility_type", "evidence_ids": evidence_ids, "status": type_status}
        )

    hospital["conflicting_fields"] = sorted(conflicts)
    for name, present in (
        ("registration_status", hospital["registration_status"] != "unknown"),
        ("system_of_medicine", hospital["system_of_medicine"] != "unknown"),
        ("registration_applied_date", hospital["registration_applied_date"] is not None),
        ("facility_type", hospital["facility_type"] != "unknown"),
    ):
        if present and name in hospital["missing_fields"]:
            hospital["missing_fields"] = [m for m in hospital["missing_fields"] if m != name]
    hospital["evidence_ids"] = list(dict.fromkeys([*hospital["evidence_ids"], *evidence_ids]))


def referral_eligible(hospital: dict[str, Any]) -> bool:
    """Demo directory flag, not clinical approval: resolved identity, hospital-family facility
    type and a verified registry status. Everything else is excluded from referral."""
    return (
        hospital["identity_match_status"] == "resolved"
        and hospital["facility_type"] in HOSPITAL_FAMILY
        and hospital["registration_status"] == "verified"
    )
