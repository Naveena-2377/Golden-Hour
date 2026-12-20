"""Tests for scripts/v2/merge_hospital_sources.py (hospital identity merge).

Offline and deterministic. Uses the script's pure functions on small in-memory records; the
output-file checks skip when the local staging outputs are absent (fresh clone).
Run with: SERVICE_MODE=mock .venv/Scripts/python.exe -m pytest tests/python/test_hospital_merge.py
"""

from __future__ import annotations

import csv
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "v2" / "merge_hospital_sources.py"
STAGING = ROOT / "data" / "statewide" / "staging"
BOUNDARY = ROOT / "data" / "raw" / "boundaries" / "tamil_nadu_admin1.geojson"


def _load():
    spec = importlib.util.spec_from_file_location("merge_hospital_sources", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


m = _load()
RESTRICTED = "permission_required_unresolved"
PUBLIC = "attribution_share_alike"


def _rec(
    rid: str, name: str, district: str | None, lat: float | None = None, lon: float | None = None
) -> dict:
    return {
        "hospital_id": rid,
        "name_clean": name,
        "core": m.name_core(name),
        "head": m.name_head(name),
        "district": district,
        "lat": lat,
        "lon": lon,
        "usable": lat is not None,
        "sid": f"release:{rid}",
        "group": "nk48_directory",
        "licence": RESTRICTED,
    }


RELEASES = {
    "R1": _rec("R1", "Sri Test Hospital, Vellore", "Vellore", 12.9200, 79.1300),
    "R2": _rec("R2", "Apollo Clinic", "Chennai", 13.0800, 80.2700),
    "R3": _rec("R3", "Govt Medical College, Sivagangai", "Sivaganga", 9.8450, 78.4800),
    "R4": _rec("R4", "M.M.Hospital, Namakkal", "Namakkal", 11.2200, 78.1600),
    "R5": _rec("R5", "Shared Name Hospital", "Coimbatore", 11.0100, 76.9600),
    "R6": _rec("R6", "Shared Name Hospital", "Coimbatore", 11.0110, 76.9610),
}
INDEX: dict[str, set] = {}
for _rid, _r in RELEASES.items():
    for _t in _r["core"].split():
        INDEX.setdefault(_t, set()).add(_rid)


def _match(rec: dict) -> dict:
    return m.fuzzy_identity(rec, RELEASES, INDEX)


# --------------------------------------------------------------------------- name normalisation


def test_normalise_text_strips_accents_case_and_punctuation():
    assert m.normalise_text("Sri  Rámaswamy-Hospital & Co.") == "sri ramaswamy hospital and co"
    assert m.normalise_text("M.R. Hospital") == "m r hospital"


def test_name_core_drops_common_suffixes_but_keeps_distinctive_words():
    assert m.name_core("Government Medical College Hospital, Dindigul") == "dindigul"
    assert m.name_core("Apollo Clinic") == "apollo"
    # A name made only of generic words keeps its tokens rather than becoming empty.
    assert m.name_core("Govt Hospital") == "govt hospital"


def test_clean_display_name_removes_place_suffix_and_placeholders():
    assert m.clean_display_name("Cluny Hospital,Cuddalore TN.") == "Cluny Hospital, Cuddalore"
    assert m.clean_display_name("null") is None
    assert m.clean_display_name("  ") is None


def test_name_similarity_requires_matching_initials():
    a, b = m.name_core("M.R. Hospital, Namakkal"), m.name_core("M.M.Hospital, Namakkal")
    assert m.name_similarity(a, b) == 0.0
    assert m.name_similarity(m.name_core("Shifa Hospital"), m.name_core("Shifa Hospital")) == 1.0


# --------------------------------------------------------------------------- match rule


def test_match_needs_name_district_and_coordinates_when_both_exist():
    rec = _rec("S1", "Sri Test Hospital, Vellore", "Vellore", 12.9201, 79.1301)
    res = _match(rec)
    assert res["status"] == "matched_high"
    assert res["rid"] == "R1"
    assert res["basis"] == "name+district+coords_lt_500m"


def test_same_name_and_district_but_far_coordinates_is_not_a_match():
    rec = _rec("S2", "Sri Test Hospital", "Vellore", 12.9200, 79.2300)  # about 10 km away
    res = _match(rec)
    assert res["status"] == "review"
    assert res["reason"] == "name_only_agreement_district_or_distance_failed"


def test_same_name_but_district_disagrees_goes_to_review_not_match():
    rec = _rec("S3", "Sri Test Hospital", "Chennai")
    res = _match(rec)
    assert res["status"] == "review"


def test_name_and_district_without_source_coordinates_is_high_with_stated_basis():
    rec = _rec("S4", "Sri Test Hospital", "Vellore")  # no coordinate pair to compare
    res = _match(rec)
    assert res["status"] == "matched_high"
    assert res["basis"] == "name+district (no coordinate pair to compare)"


def test_two_candidates_go_to_review():
    rec = _rec("S5", "Shared Name Hospital", "Coimbatore", 11.0105, 76.9605)
    res = _match(rec)
    assert res["status"] == "review"
    assert res["reason"] == "multiple_candidates"


def test_place_name_only_is_too_generic_for_high_match():
    rec = _rec("S6", "Sivagangai PHC", "Sivaganga", 9.8460, 78.4810)
    res = _match(rec)
    assert res["status"] == "review"
    assert res["reason"] == "generic_place_name_only"


def test_no_usable_name_is_unmatched():
    rec = _rec("S7", "", "Vellore", 12.92, 79.13)
    assert _match(rec)["status"] == "unmatched"


# --------------------------------------------------------------------------- coordinates


@pytest.mark.skipif(not BOUNDARY.exists(), reason="Tamil Nadu boundary absent (data/raw is git-ignored)")
def test_out_of_state_coordinate_is_flagged_and_not_usable():
    # Bengaluru, Karnataka: outside the Tamil Nadu polygon.
    c = m.check_coord("12.9716", "77.5946", "test")
    assert "outside_tamil_nadu" in c["flags"]
    assert c["usable"] is False
    assert c["lat"] == pytest.approx(12.9716)


@pytest.mark.skipif(not BOUNDARY.exists(), reason="Tamil Nadu boundary absent (data/raw is git-ignored)")
def test_in_state_coordinate_is_usable():
    c = m.check_coord("13.0827", "80.2707", "test")  # Chennai
    assert c["usable"] is True
    assert c["flags"] == []


def test_coordinate_agreement_needs_two_independent_groups():
    a = {
        "lat": 11.0,
        "lon": 78.0,
        "group": "nk48_directory",
        "sid": "release:a",
        "licence": RESTRICTED,
    }
    b_same_group = {
        "lat": 11.0005,
        "lon": 78.0005,
        "group": "nk48_directory",
        "sid": "nk48:b",
        "licence": RESTRICTED,
    }
    b_other = {
        "lat": 11.0005,
        "lon": 78.0005,
        "group": "hf_tn_govt",
        "sid": "hf:b",
        "licence": PUBLIC,
    }
    _, status, _, _ = m.pick_coordinate([a, b_same_group])
    assert status == "single_source"
    pref, status, _members, _ = m.pick_coordinate([a, b_other])
    assert status == "agreed_multi_source"
    assert pref["sid"] == "release:a"  # NK48 directory preferred for the value


def test_haversine_matches_known_distance():
    # One thousandth of a degree of latitude is about 111 m.
    assert m.haversine_m(11.0, 78.0, 11.001, 78.0) == pytest.approx(111.2, rel=0.01)


# --------------------------------------------------------------------------- phones and unknowns


def test_phone_digits_only_and_plus91_handling():
    p = m.clean_phone("+91 98765-43210", "test", "lbl")
    assert p["e164"] == "+919876543210"
    assert p["verified"] is False
    trunk = m.clean_phone("044-23456789", "test", "lbl")
    assert trunk["national"] == "4423456789"
    assert trunk["e164"] == "+914423456789"


def test_placeholder_values_stay_unknown_not_zero():
    assert m.clean_phone("0000000000", "test", "lbl") is None
    assert m.clean_phone("null", "test", "lbl") is None
    assert m.map_district("", "test") == (None, "missing")
    c = m.check_coord("", "", "test")
    assert c["lat"] is None and c["usable"] is False
    assert m.field_from([], public=False) == ("", "", "", "unknown", 0)


def test_district_variants_map_to_official_names():
    assert m.DISTRICT_INDEX[m.key_of("Viluppuram")] == "Villupuram"
    assert m.DISTRICT_INDEX[m.key_of("Tuticorin")] == "Thoothukudi"
    assert m.DISTRICT_INDEX[m.key_of("The Nilgiris")] == "The Nilgiris"
    assert len(m.DISTRICTS_38) == 38


# --------------------------------------------------------------------------- licence gating


def test_licence_restricted_value_never_reaches_public_choice():
    vals = [("Restricted Name", "release:R1", RESTRICTED, "documented_listed")]
    value, _, _, _, _ = m.field_from(vals, public=True)
    assert value == ""


def test_public_choice_uses_only_public_eligible_source():
    vals = [
        ("Restricted Name", "release:R1", RESTRICTED, "documented_listed"),
        ("Public Name", "hf:1", PUBLIC, "source_listed_unverified"),
    ]
    canonical_value, _, _, _, _ = m.field_from(vals, public=False)
    public_value, _, _, _, _ = m.field_from(vals, public=True)
    assert canonical_value == "Restricted Name"
    assert public_value == "Public Name"


def test_public_projection_has_no_restricted_or_internal_columns():
    row = {
        "hospital_id": "R1",
        "name_public": "",
        "district_public": "",
        "ownership_public": "unknown",
        "lat_public": "",
        "lon_public": "",
        "coord_public_source": "",
        "phone_values_public": "",
        "website_values_public": "",
        "name": "Restricted Name",
        "release_name": "Restricted Name",
        "phone_values": "+919876543210",
        "capability_lead_ids": "kb_lead:ct",
    }
    out = m.public_projection(row)
    assert set(out) == set(m.PUBLIC_COLUMNS)
    assert "Restricted Name" not in out.values()
    assert "+919876543210" not in out.values()
    assert out["operational_status"] == "unknown"


def test_canonical_public_columns_exclude_restricted_fields():
    assert "release_name" not in m.PUBLIC_COLUMNS
    assert "phone_values" not in m.PUBLIC_COLUMNS
    assert "capability_lead_ids" not in m.PUBLIC_COLUMNS


# --------------------------------------------------------------------------- capabilities


def test_head_matches_when_release_name_carries_place_suffix():
    # "Cluny Hospital, Cuddalore TN." and a source row "Cluny Hospital" share a facility head.
    rel = {"RX": _rec("RX", "Cluny Hospital, Cuddalore", "Cuddalore", 11.8432, 79.7268)}
    idx = m.build_release_token_index(rel)
    rec = _rec("SX", "Cluny Hospital", "Cuddalore", 11.8433, 79.7269)
    res = m.fuzzy_identity(rec, rel, idx)
    assert res["status"] == "matched_high"
    assert res["rid"] == "RX"


def test_no_capability_is_promoted_to_documented_in_source():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "documented_in_source" not in source
    assert "capability_status_verified" not in source


def test_capability_status_is_unverified_lead_or_unknown_in_outputs():
    path = STAGING / "hospitals_canonical.csv"
    if not path.exists():
        pytest.skip("staging output absent; run scripts/v2/merge_hospital_sources.py")
    with path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert rows, "canonical file is empty"
    assert {r["capability_status"] for r in rows} <= {"unverified_lead", "unknown"}
    assert all(r["operational_status"] == "unknown" for r in rows)
    assert all(r["coord_state_status"] in ("source_listed_unverified", "unknown") for r in rows)
    assert all(r["phone_verified"] in ("false", "") for r in rows)


def test_canonical_has_one_row_per_release_hospital():
    path = STAGING / "hospitals_canonical.csv"
    if not path.exists():
        pytest.skip("staging output absent; run scripts/v2/merge_hospital_sources.py")
    with path.open(encoding="utf-8", newline="") as fh:
        ids = [r["hospital_id"] for r in csv.DictReader(fh)]
    assert len(ids) == len(set(ids))
    assert len(ids) == 2569
