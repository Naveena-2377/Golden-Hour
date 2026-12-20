"""WS5: v2 region pack build, validation, manifest hash checks and overlay output rules.

All databases live in pytest tmp_path. Routing is a fake client with the same ``matrix`` shape as
OSRMTableClient, so no test depends on a running OSRM service.
"""

from __future__ import annotations

import copy
import json
import math
import sqlite3
from pathlib import Path

import pytest

import pipeline.v2_pack as vp
from pipeline._common import PackValidationError, RoutingError, haversine_m
from api.v2.enrichment import load_overlay
from pipeline.v2_pack import (
    MOCK_RULE_LABEL,
    PackOSRMTableClient,
    build_region_pack,
    overlay_for_scope,
    validate_region_pack,
    verify_manifest,
)

ROOT = Path(__file__).resolve().parents[2]
REAL_RELEASE = ROOT / "data" / "statewide" / "releases" / "statewide-001" / "tamil_nadu_hospitals.db"

HOSPITALS = [
    # id, name, district, lat, lon, coords_source, coords_verified
    ("H-001", "Alpha Govt", "Chennai", 13.080, 80.270, "registry", 0),
    ("H-002", "Beta Private", "Chennai", 13.090, 80.280, "osm", 0),
    ("H-003", "Gamma Taluk", "Chennai", 13.100, 80.260, None, 0),
    ("H-004", "Delta Far", "Madurai", 9.925, 78.120, "osm", 0),
    ("H-005", "Epsilon Far", "Madurai", 9.930, 78.130, "osm", 0),
]
NO_COORDS = ("H-900", "No Coords", "Chennai", None, None, None, 0)


def _make_release(path: Path, *, demo: int = 1, synthetic: int = 0, extra: list | None = None,
                  lat_override: dict | None = None) -> Path:
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE v2_dataset_release (dataset_version TEXT PRIMARY KEY, schema_version TEXT NOT NULL,
            generated_at TEXT NOT NULL, source_cutoff TEXT, state TEXT NOT NULL, demo INTEGER NOT NULL,
            synthetic INTEGER NOT NULL);
        CREATE TABLE v2_hospital (hospital_id TEXT PRIMARY KEY, name_en TEXT NOT NULL, district TEXT,
            lat REAL, lon REAL, coordinate_source TEXT, coordinates_verified INTEGER NOT NULL,
            ownership TEXT NOT NULL DEFAULT 'gov', facility_type TEXT NOT NULL DEFAULT 'hospital',
            referral_eligible INTEGER NOT NULL DEFAULT 0, synthetic INTEGER NOT NULL DEFAULT 0);
        """
    )
    con.execute(
        "INSERT INTO v2_dataset_release VALUES ('demo-test', '2.0.0', '2026-12-19T00:00:00Z', NULL, 'Tamil Nadu', ?, ?)",
        (demo, synthetic),
    )
    rows = list(HOSPITALS) + [NO_COORDS] + (extra or [])
    for hid, name, dist, lat, lon, csrc, cver in rows:
        if lat_override and hid in lat_override:
            lat = lat_override[hid]
        con.execute(
            "INSERT INTO v2_hospital (hospital_id, name_en, district, lat, lon, coordinate_source, "
            "coordinates_verified, ownership, referral_eligible) VALUES (?,?,?,?,?,?,?,'gov',1)",
            (hid, name, dist, lat, lon, csrc, cver),
        )
    con.commit()
    con.close()
    return path


class FakeRouting:
    """Deterministic road-like fake: duration = 1.2 x straight line at 15 m/s. Pairs in ``unroutable`` are None."""

    def __init__(self, unroutable: set[str] | None = None) -> None:
        self.unroutable = unroutable or set()
        self.calls = 0

    def matrix(self, sources, destinations, *, bearings=None):
        self.calls += 1
        out = []
        for s in sources:
            row = []
            for d in destinations:
                if d.get("_id") in self.unroutable:
                    row.append(None)
                    continue
                metres = haversine_m(s["lon"], s["lat"], d["lon"], d["lat"])
                row.append((metres * 1.2 / 15.0, metres * 1.2))
            out.append(row)
        return out


def _rules(path: Path, *, status: str = "draft", approved_by: str | None = None) -> Path:
    path.write_text(
        f"version: \"0.1-test\"\nstatus: {status}\napproved_by: {json.dumps(approved_by)}\n"
        "approved_on: null\nthresholds: {}\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def release(tmp_path: Path) -> Path:
    return _make_release(tmp_path / "release.db")


@pytest.fixture
def out_dir(tmp_path: Path, monkeypatch) -> Path:
    root = tmp_path / "out" / "packs"
    monkeypatch.setattr(vp, "PACK_ROOT", root.resolve())
    return root


@pytest.fixture
def draft_rules(tmp_path: Path) -> Path:
    return _rules(tmp_path / "rules.yaml")


def _build(release, draft_rules, out_dir, **kw):
    return build_region_pack(
        release,
        routing_client=kw.pop("routing_client", FakeRouting()),
        output_dir=kw.pop("output_dir", out_dir),
        rules_path=kw.pop("rules_path", draft_rules),
        built_at=kw.pop("built_at", None),
        **kw,
    )


def _pack(result) -> dict:
    return json.loads(Path(result["pack_path"]).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# build


def test_build_demo_pack_from_release_with_observed_routing_and_manifest(release, draft_rules, out_dir):
    result = _build(release, draft_rules, out_dir, version="2026.12.1")
    pack = _pack(result)
    assert pack["schema"] == vp.SCHEMA
    assert pack["demo"] is True and pack["synthetic"] is False
    assert pack["rules"]["label"] == MOCK_RULE_LABEL and pack["rules"]["status"] == "draft"
    assert pack["routing"]["source"] == "osrm_table_observed"
    assert pack["routing"]["traffic_aware"] is False
    assert pack["release"]["dataset_version"] == "demo-test"
    # The H-003 row has no coordinates in the NO_COORDS fixture: excluded and counted, not invented
    ids = [h["id"] for h in pack["hospitals"]]
    assert "H-900" not in ids
    assert pack["excluded_without_coordinates"] == 1
    # every hospital has coordinates
    assert all(isinstance(h["lat"], float) and isinstance(h["lon"], float) for h in pack["hospitals"])
    # travel times are integer seconds from the routing client (never straight line metres)
    assert pack["travel"] and all(isinstance(x, int) for row in pack["travel"] for x in row)
    assert result["size_bytes"] < vp.MAX_PACK_BYTES
    assert result["redistribution"] == "release_only"


def test_manifest_hash_and_size_match_file_bytes(release, draft_rules, out_dir):
    result = _build(release, draft_rules, out_dir, version="2026.12.1")
    manifest = json.loads(Path(result["manifest_path"]).read_text(encoding="utf-8"))
    raw = Path(result["pack_path"]).read_bytes()
    assert manifest["sha256"] == vp.sha256_hex(raw) == result["sha256"]
    assert manifest["size_bytes"] == len(raw)
    assert manifest["pack_id"] == "tn-statewide"
    assert verify_manifest(result["pack_path"], result["manifest_path"])["version"] == "2026.12.1"


def test_tampered_pack_fails_manifest_check(release, draft_rules, out_dir):
    result = _build(release, draft_rules, out_dir, version="2026.12.1")
    pack_path = Path(result["pack_path"])
    data = json.loads(pack_path.read_text(encoding="utf-8"))
    data["hospitals"][0]["name"] = "Changed"
    pack_path.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    with pytest.raises(PackValidationError, match="SHA-256"):
        verify_manifest(pack_path, result["manifest_path"])


def test_existing_version_is_not_overwritten(release, draft_rules, out_dir):
    _build(release, draft_rules, out_dir, version="2026.12.1")
    with pytest.raises(PackValidationError, match="already exists"):
        _build(release, draft_rules, out_dir, version="2026.12.1")


def test_scope_by_district_selects_only_that_district(release, draft_rules, out_dir):
    result = _build(release, draft_rules, out_dir, version="2026.12.1", district="Madurai")
    pack = _pack(result)
    assert pack["pack_id"] == "tn-madurai"
    assert {h["id"] for h in pack["hospitals"]} == {"H-004", "H-005"}


def test_unroutable_pairs_are_omitted_and_counted_never_estimated(release, draft_rules, out_dir):
    class Partial(FakeRouting):
        def matrix(self, sources, destinations, *, bearings=None):
            rows = super().matrix(sources, destinations)
            # every pair towards H-002 (index 1 among candidates) is unroutable
            return [[None if i == 1 else cell for i, cell in enumerate(row)] for row in rows]

    result = _build(release, draft_rules, out_dir, version="2026.12.1", routing_client=Partial())
    pack = _pack(result)
    # 5 hospitals with coordinates, k=5 -> 4 candidates each -> 20 ordered pairs in total
    assert len(pack["hospitals"]) == 5
    assert pack["unroutable_pairs"] > 0
    assert len(pack["travel"]) + pack["unroutable_pairs"] == 20
    assert all(row[2] > 0 for row in pack["travel"])


def test_all_unroutable_builds_empty_travel_not_straight_line(release, draft_rules, out_dir):
    class Nothing(FakeRouting):
        def matrix(self, sources, destinations, *, bearings=None):
            return [[None for _ in destinations] for _ in sources]

    pack = _pack(_build(release, draft_rules, out_dir, version="2026.12.1", routing_client=Nothing()))
    assert pack["travel"] == []
    assert pack["unroutable_pairs"] > 0


# ---------------------------------------------------------------------------
# rule set approval and demo flag


def test_non_demo_release_with_unapproved_rules_builds_with_mock_label(tmp_path, out_dir, draft_rules):
    release = _make_release(tmp_path / "nondemo.db", demo=0)
    pack = _pack(_build(release, draft_rules, out_dir, version="2026.12.1"))
    assert pack["demo"] is False
    assert pack["rules"]["status"] == "draft" and pack["rules"]["label"] == "MOCK RULE, NOT CLINICAL"


def test_non_demo_release_with_approved_rules_builds_without_mock_label(tmp_path, out_dir):
    release = _make_release(tmp_path / "nondemo.db", demo=0)
    rules = _rules(tmp_path / "approved.yaml", status="approved", approved_by="Clinical lead")
    pack = _pack(_build(release, rules, out_dir, version="2026.12.1"))
    assert pack["demo"] is False
    assert pack["rules"]["status"] == "approved" and pack["rules"]["label"] is None


def test_approved_status_without_approver_is_treated_as_draft(tmp_path, out_dir):
    release = _make_release(tmp_path / "nondemo.db", demo=0)
    rules = _rules(tmp_path / "noapprover.yaml", status="approved", approved_by=None)
    pack = _pack(_build(release, rules, out_dir, version="2026.12.1"))
    assert pack["rules"]["status"] == "draft" and pack["rules"]["label"] == "MOCK RULE, NOT CLINICAL"


def test_synthetic_release_is_refused(tmp_path, out_dir, draft_rules):
    release = _make_release(tmp_path / "synthetic.db", synthetic=1)
    with pytest.raises(PackValidationError, match="synthetic"):
        _build(release, draft_rules, out_dir, version="2026.12.1")


# ---------------------------------------------------------------------------
# validation failure cases


_COUNTER = iter(range(10_000))


def _valid_pack(release, draft_rules, out_dir) -> dict:
    # a fresh directory per call so repeated calls in one test never collide on the version
    target = out_dir / f"run-{next(_COUNTER)}"
    return copy.deepcopy(_pack(_build(release, draft_rules, target, version="2026.12.1")))


def test_validate_refuses_oversize_pack(release, draft_rules, out_dir, monkeypatch):
    pack = _valid_pack(release, draft_rules, out_dir)
    monkeypatch.setattr(vp, "MAX_PACK_BYTES", 200)
    with pytest.raises(PackValidationError, match="byte budget"):
        validate_region_pack(pack)


def test_build_refuses_oversize_pack_without_writing(release, draft_rules, out_dir, monkeypatch):
    monkeypatch.setattr(vp, "MAX_PACK_BYTES", 200)
    with pytest.raises(PackValidationError, match="byte budget"):
        _build(release, draft_rules, out_dir, version="2026.12.1")
    assert not out_dir.exists() or not any(out_dir.rglob("*.json"))


def test_validate_refuses_missing_coordinates(release, draft_rules, out_dir):
    pack = _valid_pack(release, draft_rules, out_dir)
    pack["hospitals"][0]["lat"] = None
    with pytest.raises(PackValidationError, match="no coordinates"):
        validate_region_pack(pack)


def test_validate_accepts_unapproved_rules_when_labelled_even_if_not_demo(release, draft_rules, out_dir):
    pack = _valid_pack(release, draft_rules, out_dir)
    pack["demo"] = False
    validate_region_pack(pack)
    pack = _valid_pack(release, draft_rules, out_dir)
    pack["rules"]["label"] = None
    with pytest.raises(PackValidationError, match="MOCK RULE"):
        validate_region_pack(pack)


def test_validate_refuses_non_osrm_travel_source(release, draft_rules, out_dir):
    pack = _valid_pack(release, draft_rules, out_dir)
    pack["routing"]["source"] = "straight_line"
    with pytest.raises(PackValidationError, match="observed OSRM"):
        validate_region_pack(pack)


def test_validate_refuses_schema_mismatch(release, draft_rules, out_dir):
    pack = _valid_pack(release, draft_rules, out_dir)
    pack["schema"] = "golden-hour.corridor-pack/1"
    with pytest.raises(PackValidationError, match="schema"):
        validate_region_pack(pack)
    pack = _valid_pack(release, draft_rules, out_dir)
    pack["extra_field"] = 1
    with pytest.raises(PackValidationError, match="keys"):
        validate_region_pack(pack)


def test_validate_refuses_ids_not_in_release(release, draft_rules, out_dir):
    pack = _valid_pack(release, draft_rules, out_dir)
    pack["hospitals"][0]["id"] = "H-NOT-IN-RELEASE"
    with pytest.raises(PackValidationError, match="not in the release"):
        validate_region_pack(pack, release_db=release)


def test_validate_refuses_coordinates_that_differ_from_release(release, draft_rules, out_dir):
    pack = _valid_pack(release, draft_rules, out_dir)
    pack["hospitals"][0]["lat"] = pack["hospitals"][0]["lat"] + 0.01
    with pytest.raises(PackValidationError, match="differ from the release"):
        validate_region_pack(pack, release_db=release)


def test_validate_refuses_travel_rows_that_reference_unknown_hospital(release, draft_rules, out_dir):
    pack = _valid_pack(release, draft_rules, out_dir)
    pack["travel"].append([0, 99, 60, 500])
    with pytest.raises(PackValidationError, match="unknown hospital"):
        validate_region_pack(pack)


def test_validate_refuses_non_positive_duration(release, draft_rules, out_dir):
    pack = _valid_pack(release, draft_rules, out_dir)
    pack["travel"][0][2] = 0
    with pytest.raises(PackValidationError, match="duration"):
        validate_region_pack(pack)


def test_validate_refuses_bad_coordinates(release, draft_rules, out_dir):
    pack = _valid_pack(release, draft_rules, out_dir)
    pack["hospitals"][0]["lat"] = 123.0
    with pytest.raises(PackValidationError, match="invalid coordinates"):
        validate_region_pack(pack)


def test_validate_manifest_mismatch_refused(release, draft_rules, out_dir):
    result = _build(release, draft_rules, out_dir, version="2026.12.1")
    pack = _pack(result)
    manifest = json.loads(Path(result["manifest_path"]).read_text(encoding="utf-8"))
    manifest["version"] = "2026.12.2"
    with pytest.raises(PackValidationError, match="pack_id or version"):
        validate_region_pack(pack, manifest=manifest)


# ---------------------------------------------------------------------------
# overlay-derived fields


OVERLAY = {"H-001": {"helpline_verified_on": "2026-12-01", "emergency_listed": True}}


def test_overlay_pack_is_unresolved_and_written_only_under_packs_dir(release, draft_rules, out_dir):
    result = _build(release, draft_rules, out_dir, version="2026.12.1", overlay=OVERLAY)
    pack = _pack(result)
    assert result["redistribution"] == "unresolved"
    assert pack["overlay_fields"] == ["emergency_listed", "helpline_verified_on"]
    h1 = next(h for h in pack["hospitals"] if h["id"] == "H-001")
    assert h1["overlay"]["emergency_listed"] is True
    manifest = json.loads(Path(result["manifest_path"]).read_text(encoding="utf-8"))
    assert manifest["redistribution"] == "unresolved"


def test_overlay_pack_refused_outside_packs_dir(release, draft_rules, tmp_path, out_dir):
    with pytest.raises(PackValidationError, match="data/out/packs"):
        _build(release, draft_rules, out_dir, version="2026.12.1", overlay=OVERLAY,
               output_dir=tmp_path / "elsewhere")


def test_overlay_pack_refused_for_tracked_helper_path(release, draft_rules, out_dir):
    tracked = ROOT / "web" / "helper" / "public" / "packs"
    with pytest.raises(PackValidationError, match="data/out/packs"):
        _build(release, draft_rules, out_dir, version="2026.12.1", overlay=OVERLAY, output_dir=tracked)
    assert not (tracked / "tn-statewide").exists()


def test_release_only_pack_cannot_claim_unresolved_redistribution(release, draft_rules, out_dir):
    pack = _valid_pack(release, draft_rules, out_dir)
    pack["redistribution"] = "unresolved"
    with pytest.raises(PackValidationError, match="release_only"):
        validate_region_pack(pack)


def test_overlay_pack_must_be_unresolved(release, draft_rules, out_dir):
    result = _build(release, draft_rules, out_dir, version="2026.12.1", overlay=OVERLAY)
    pack = _pack(result)
    pack["redistribution"] = "release_only"
    with pytest.raises(PackValidationError, match="unresolved"):
        validate_region_pack(pack)


def test_overlay_field_names_and_values_are_checked(release, draft_rules, out_dir):
    with pytest.raises(PackValidationError, match="not allowed"):
        _build(release, draft_rules, out_dir, version="2026.12.1",
               overlay={"H-001": {"Bad Name": 1}})
    with pytest.raises(PackValidationError, match="scalar"):
        _build(release, draft_rules, out_dir, version="2026.12.1",
               overlay={"H-001": {"nested": {"a": 1}}})


def _overlay_db(path: Path, *, release_version: str = "demo-test", links=True) -> Path:
    """Synthetic overlay with the tables the loader reads. T-1 and T-4 link to H-001 and H-004."""
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE hospital_enrichment (hospital_id TEXT PRIMARY KEY);
        CREATE TABLE capability_evidence (evidence_seq INTEGER PRIMARY KEY, hospital_id TEXT, field TEXT,
            value TEXT, status TEXT, source_id TEXT, source_period TEXT, page TEXT, note TEXT);
        CREATE TABLE identity_review (review_seq INTEGER PRIMARY KEY, source_id TEXT, decision TEXT,
            candidate_hospital_id TEXT);
        CREATE TABLE release_link (hospital_id TEXT PRIMARY KEY, release_hospital_id TEXT,
            release_dataset_version TEXT, method TEXT);
        CREATE TABLE source_registry (source_id TEXT PRIMARY KEY);
        """
    )
    if links:
        con.executemany(
            "INSERT INTO release_link VALUES (?, ?, ?, 'test')",
            [("T-1", "H-001", release_version), ("T-4", "H-004", release_version)],
        )
    con.executemany(
        "INSERT INTO capability_evidence (hospital_id, field, value, status, source_id) VALUES (?,?,?,?,?)",
        [
            ("T-1", "ct_scanner_centre", "listed", "documented_directory", "SRC_A"),
            ("T-1", "directory_phone", "0000-000001", "documented_directory", "SRC_A"),
            ("T-1", "mri_centre", "listed", "unverified_note", "SRC_A"),
            ("T-2", "ct_128_slice_centre", "listed", "documented_directory", "SRC_B"),
            ("T-4", "mri_centre", "listed", "documented_directory", "SRC_A"),
        ],
    )
    con.executemany(
        "INSERT INTO identity_review (source_id, decision, candidate_hospital_id) VALUES (?,?,?)",
        [
            ("SRC_A", "matched_unambiguous", "T-1"),
            ("SRC_A", "matched_unambiguous", "T-4"),
            ("SRC_B", "ambiguous_review", "T-2"),
        ],
    )
    con.commit()
    con.close()
    return path


def test_overlay_scope_attaches_only_identity_matched_documented_fields(tmp_path, release):
    index = load_overlay(_overlay_db(tmp_path / "overlay.sqlite"))
    mapping = overlay_for_scope(index, release, district="Chennai")
    # H-001 only. The unverified note and the ambiguous T-2 row never become fields.
    assert mapping == {"H-001": {"ct_scanner_centre": "listed", "directory_phone": "0000-000001"}}
    statewide = overlay_for_scope(index, release)
    assert set(statewide) == {"H-001", "H-004"}
    assert statewide["H-004"] == {"mri_centre": "listed"}


def test_overlay_scope_not_configured_gives_no_overlay(tmp_path, release):
    assert overlay_for_scope(load_overlay(None), release) == {}
    assert overlay_for_scope(load_overlay(tmp_path / "missing.sqlite"), release) == {}


def test_overlay_scope_refuses_unlinked_or_unreadable_overlay(tmp_path, release):
    unlinked = load_overlay(_overlay_db(tmp_path / "unlinked.sqlite", links=False))
    with pytest.raises(PackValidationError, match="unavailable"):
        overlay_for_scope(unlinked, release)
    broken = tmp_path / "broken.sqlite"
    broken.write_bytes(b"not a sqlite database")
    with pytest.raises(PackValidationError, match="unavailable"):
        overlay_for_scope(load_overlay(broken), release)


def test_overlay_scope_refuses_a_different_release_version(tmp_path, release):
    index = load_overlay(_overlay_db(tmp_path / "overlay.sqlite", release_version="other-release"))
    with pytest.raises(PackValidationError, match="different release"):
        overlay_for_scope(index, release)


def test_overlay_pack_built_from_scope_is_unresolved_and_counts_hospitals(tmp_path, release, draft_rules, out_dir):
    index = load_overlay(_overlay_db(tmp_path / "overlay.sqlite"))
    mapping = overlay_for_scope(index, release, district="Chennai")
    result = _build(release, draft_rules, out_dir, version="2026.12.1", overlay=mapping)
    assert result["redistribution"] == "unresolved"
    assert result["hospitals_with_overlay"] == 1
    assert _pack(result)["overlay_fields"] == ["ct_scanner_centre", "directory_phone"]


# ---------------------------------------------------------------------------
# OSRM client tolerance and input checks


class _Transport:
    def __init__(self, durations, distances):
        self.durations, self.distances = durations, distances

    def __call__(self, url, timeout):
        return {
            "code": "Ok",
            "durations": self.durations,
            "distances": self.distances,
            "sources": [{"location": [80.27, 13.08], "distance": 0.0}],
            "destinations": [{"location": [80.28, 13.09], "distance": 0.0}],
        }


def test_osrm_rounding_negative_distance_is_clamped_to_zero():
    client = PackOSRMTableClient("http://127.0.0.1:1", transport=_Transport([[0]], [[-0.1]]))
    cells = client.matrix([{"lat": 13.08, "lon": 80.27}], [{"lat": 13.09, "lon": 80.28}])
    assert cells == [[(0.0, 0.0)]]


def test_osrm_large_negative_distance_is_still_rejected():
    client = PackOSRMTableClient("http://127.0.0.1:1", transport=_Transport([[10]], [[-5]]))
    with pytest.raises(RoutingError):
        client.matrix([{"lat": 13.08, "lon": 80.27}], [{"lat": 13.09, "lon": 80.28}])


def test_make_osrm_client_requires_url():
    with pytest.raises(PackValidationError, match="OSRM_URL"):
        vp.make_osrm_client("")


def test_k_and_scope_arguments_are_checked(release, draft_rules, out_dir):
    with pytest.raises(PackValidationError, match="k must"):
        _build(release, draft_rules, out_dir, version="2026.12.1", k=0)
    with pytest.raises(PackValidationError, match="district or bbox"):
        _build(release, draft_rules, out_dir, version="2026.12.1", district="Chennai", bbox=(1, 1, 2, 2))


def test_real_release_builds_validates_with_fake_routing(tmp_path, out_dir, draft_rules):
    if not REAL_RELEASE.exists():
        pytest.skip("local statewide release not present")
    result = build_region_pack(
        REAL_RELEASE,
        routing_client=FakeRouting(),
        output_dir=out_dir,
        rules_path=draft_rules,
        district="Coimbatore",
        version="2026.12.1",
    )
    pack = _pack(result)
    validate_region_pack(pack, release_db=REAL_RELEASE)
    assert result["size_bytes"] < vp.MAX_PACK_BYTES
    assert pack["release"]["dataset_version"] == "statewide-001"
    assert math.isfinite(sum(h["lat"] for h in pack["hospitals"]))
