"""Tamil Nadu district normalization to the official 38-district vocabulary.

Raw spellings come from the CMCHIS CSV exports (data contract, sections 2 and 6).
Source evidence keeps the raw spelling; only the canonical name is stored on hospitals.
"""

from __future__ import annotations

OFFICIAL_DISTRICTS: tuple[str, ...] = (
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
    "The Nilgiris",
    "Perambalur",
    "Pudukkottai",
    "Ramanathapuram",
    "Ranipet",
    "Salem",
    "Sivaganga",
    "Tenkasi",
    "Thanjavur",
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
)

# Canonical name -> spellings seen in the raw inputs (or listed in the contract workflow).
DISTRICT_SPELLINGS: dict[str, tuple[str, ...]] = {
    "Ariyalur": ("Ariyalur",),
    "Chengalpattu": ("Chengalpattu", "Chengalpet", "chengalpattu"),
    "Chennai": ("Chennai",),
    "Coimbatore": ("Coimbatore", "COIMBATORE"),
    "Cuddalore": ("Cuddalore",),
    "Dharmapuri": ("Dharmapuri",),
    "Dindigul": ("Dindigul",),
    "Erode": ("Erode", "ERODE"),
    "Kallakurichi": ("Kallakurichi", "KALLAKURICHI"),
    "Kancheepuram": ("Kancheepuram", "KANCHEEPURAM"),
    "Kanyakumari": ("Kanyakumari", "KANYAKUMARI"),
    "Karur": ("Karur",),
    "Krishnagiri": ("Krishnagiri", "KRISHNAGIRI"),
    "Madurai": ("Madurai", "MADURAI"),
    "Mayiladuthurai": ("Mayiladuthurai", "Maiyladuthurai"),
    "Nagapattinam": ("Nagapattinam",),
    "Namakkal": ("Namakkal", "NAMAKKAL"),
    "The Nilgiris": ("The Nilgiris",),
    "Perambalur": ("Perambalur",),
    "Pudukkottai": ("Pudukkottai", "Pudukottai"),
    "Ramanathapuram": ("Ramanathapuram", "RAMANATHAPURAM"),
    "Ranipet": ("Ranipet", "RANIPET"),
    "Salem": ("Salem", "SALEM"),
    "Sivaganga": ("Sivaganga", "Sivagangai", "SIVAGANGAI"),
    "Tenkasi": ("Tenkasi",),
    "Thanjavur": ("Thanjavur",),
    "Theni": ("Theni",),
    "Thoothukudi": ("Thoothukudi", "Tuticorin", "Tuitcorin"),
    "Tiruchirappalli": ("Tiruchirappalli", "Tiruchirapalli"),
    "Tirunelveli": ("Tirunelveli", "TIRUNELVELI"),
    "Tirupathur": ("Tirupathur", "Tirupattur"),
    "Tiruppur": ("Tiruppur", "TIRUPPUR"),
    "Tiruvallur": ("Tiruvallur",),
    "Tiruvannamalai": ("Tiruvannamalai",),
    "Tiruvarur": ("Tiruvarur",),
    "Vellore": ("Vellore",),
    "Villupuram": ("Villupuram",),
    "Virudhunagar": ("Virudhunagar",),
}


def _build_lookup() -> dict[str, str]:
    if len(OFFICIAL_DISTRICTS) != 38 or set(DISTRICT_SPELLINGS) != set(OFFICIAL_DISTRICTS):
        raise RuntimeError("DISTRICT_SPELLINGS keys must equal the 38 OFFICIAL_DISTRICTS")
    lookup: dict[str, str] = {}
    for canonical, spellings in DISTRICT_SPELLINGS.items():
        for spelling in spellings:
            key = " ".join(spelling.split()).casefold()
            previous = lookup.setdefault(key, canonical)
            if previous != canonical:
                raise RuntimeError(f"district spelling {spelling!r} maps to two districts")
    return lookup


_LOOKUP = _build_lookup()


def normalize_district(raw: str | None) -> tuple[str | None, str | None]:
    """Return ``(canonical_name, None)`` or ``(None, reason)``. Never guesses."""
    if raw is None or not raw.strip():
        return None, "blank_district"
    key = " ".join(raw.split()).casefold()
    canonical = _LOOKUP.get(key)
    if canonical is None:
        return None, "unknown_district_spelling"
    return canonical, None
