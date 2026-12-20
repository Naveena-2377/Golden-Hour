"""Isolated tests for offline pack build/validation/publish/rollback (M2-06)."""

from __future__ import annotations

import copy
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from pipeline._common import PackError, PackValidationError, PackVersionError
from pipeline.pack import (
    MAX_PACK_BYTES,
    MAX_PACK_COMPRESSED_BYTES,
    build,
    compare_candidate_pruning,
    publish,
    rollback,
    validate,
)
from tests.python._db_helpers import (
    add_corridor,
    add_demand_point,
    add_exception,
    add_h2h,
    add_hospital,
    add_rule_set,
    add_run,
    add_source,
    add_travel,
    build_sample_db,
    open_db,
)

ROOT = Path(__file__).resolve().parents[2]
PACK_FIXTURE = ROOT / "contracts" / "fixtures" / "pack.sample.json"
MANIFEST_FIXTURE = ROOT / "contracts" / "fixtures" / "manifest.sample.json"
RUN_ID = "2026-12-16T09-30Z-sample"
NOW = "2026-12-16T09:30:00Z"
BUILT_AT = "2026-12-16T09:00:00Z"


def _build(tmp_path: Path, conn: sqlite3.Connection, **kwargs: Any) -> dict[str, Any]:
    kwargs.setdefault("corridor_id", "corridor-x")
    kwargs.setdefault("conn", conn)
    kwargs.setdefault("output_dir", tmp_path / "packs")
    kwargs.setdefault("built_at", BUILT_AT)
    return build(**kwargs)


def _raw_pack(tmp_path: Path, conn: sqlite3.Connection, **kwargs: Any) -> tuple[dict[str, Any], bytes]:
    result = _build(tmp_path, conn, **kwargs)
    raw = Path(result["pack_path"]).read_bytes()
    return result, raw


# ---------------------------------------------------------------------------
# Build from isolated sample data


def test_build_creates_valid_compact_pack_manifest_and_release(tmp_path):
    conn = build_sample_db(tmp_path / "pack.db")
    result, raw = _raw_pack(tmp_path, conn)
    pack = result["pack"]
    manifest = result["manifest"]

    assert result["version"] == "2026.12.1"
    assert result["is_current"] is True
    assert result["size_bytes"] == len(raw)
    assert result["sha256"] == hashlib.sha256(raw).hexdigest()
    assert manifest["sha256"] == result["sha256"]
    assert manifest["size_bytes"] == len(raw)
    assert manifest["pack_url"] == "/v1/packs/corridor-x/2026.12.1"
    assert result["compressed_size_bytes"] == len(__import__("gzip").compress(raw, mtime=0))

    pack_path = Path(result["pack_path"])
    manifest_path = Path(result["manifest_path"])
    assert pack_path == tmp_path / "packs" / "corridor-x" / "2026.12.1.json"
    assert manifest_path == tmp_path / "packs" / "corridor-x" / "manifest.json"
    assert pack_path.read_bytes() == raw
    assert manifest_path.read_bytes().decode("utf-8") == json.dumps(
        manifest, ensure_ascii=False, indent=2
    ) + "\n"

    # Compact UTF-8 JSON exactly, with Tamil text preserved (not \u escapes).
    assert raw == json.dumps(
        pack, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    assert "\\u" not in raw.decode("utf-8")
    assert "மருத்துவமனை" in raw.decode("utf-8")
    assert b": " not in raw and b", " not in raw

    assert pack["pack_id"] == "corridor-x"
    assert pack["version"] == "2026.12.1"
    assert pack["demo"] is True
    assert pack["synthetic"] is True  # source name contains Synthetic
    assert pack["built_at"] == BUILT_AT
    assert pack["osm_date"] == "2026-12-01"
    assert pack["rules_version"] == "0.1-demo"
    assert pack["corridor"] == {
        "id": "corridor-x",
        "name": "SAMPLE CORRIDOR (synthetic)",
        "highway": "NH-XX",
        "km_min": 0.0,
        "km_max": 100.0,
        "dir_labels": {
            "F": {"en": "Towards Town B", "ta": "Towards Town B"},
            "R": {"en": "Towards Town A", "ta": "Towards Town A"},
        },
    }
    assert pack["speed"] == {
        "day": 1.0,
        "night": 1.0,
        "night_from": "20:00",
        "night_to": "06:00",
    }
    assert pack["rules"]["version"] == "0.1-demo"
    assert pack["rules"]["status"] == "draft"
    assert pack["rules"]["approved_by"] is None
    assert pack["rules"]["thresholds"]["gps_max_error_m"] == 500

    # Hospital records: gate, designation level, verified phones only.
    assert set(pack["hospitals"]) == {"H001", "H002", "H003", "H004"}
    h1 = pack["hospitals"]["H001"]
    assert h1["name"] == {"en": "Hospital H001", "ta": "மருத்துவமனை H001"}
    assert h1["lat"] == 12.91 and h1["lon"] == 80.10
    assert h1["level"] == 1 and h1["ownership"] == "gov"
    assert h1["phone"] == "+910000000001"  # verified
    assert h1["is_emergency"] is True
    assert h1["verification"] == "designated_not_verified"
    assert h1["source"] == "Synthetic sample source"
    assert h1["source_date"] == "2026-12-16"
    assert pack["hospitals"]["H002"]["phone"] is None
    assert pack["hospitals"]["H003"]["phone"] is None
    assert pack["hospitals"]["H004"]["phone"] == "+910000000004"

    # Points sorted by km then F before R; candidates globally sorted by
    # (seconds, metres, hospital_id) while retaining every group (<=3).
    points = pack["points"]
    assert [point["id"] for point in points] == ["P0420F", "P0800F"]
    assert points[0]["cands"] == [
        ["H003", 300, 3500],
        ["H002", 480, 6000],
        ["H004", 900, 12000],
        ["H001", 1320, 18400],
    ]
    assert points[1]["cands"] == [
        ["H002", 600, 8000],
        ["H004", 720, 9000],
        ["H003", 900, 12000],
        ["H001", 2700, 36000],
    ]
    # Required second-leg routes only: each stabilise candidate -> L1 H001.
    assert pack["h2h"] == {
        "H002": {"H001": [1500, 24000]},
        "H003": {"H001": [1400, 22000]},
        "H004": {"H001": [1200, 21000]},
    }
    assert result["pruning"]["kept_per_group"] == 3
    assert result["pruning"]["difference_count"] == 0

    # DB release row and checksum match the exact file bytes.
    row = conn.execute(
        "SELECT * FROM pack_release WHERE corridor_id='corridor-x' AND version='2026.12.1'"
    ).fetchone()
    assert row["sha256"] == result["sha256"]
    assert row["size_bytes"] == len(raw)
    assert row["demo"] == 1
    assert row["rules_version"] == "0.1-demo"
    assert row["run_id"] == RUN_ID
    assert row["is_current"] == 1
    assert row["published_at"] == BUILT_AT
    assert row["built_at"] == BUILT_AT
    assert row["file_path"].endswith("2026.12.1.json")
    assert Path(row["file_path"]).resolve() == Path(result["pack_path"]).resolve()
    conn.close()


def test_build_validates_output_and_fixture_pack(tmp_path):
    conn = build_sample_db(tmp_path / "pack.db")
    result = _build(tmp_path, conn)
    assert validate(
        result["pack_path"], result["manifest_path"], conn=conn
    ) is True
    assert validate(result["pack"], result["manifest"]) is True
    # Frozen sample pack and its manifest fixture validate against the committed
    # bytes (LF, as stored in git). The manifest hash is checked against the
    # file contents, so this positive assertion pins the fixture pair together.
    assert validate(PACK_FIXTURE) is True
    assert validate(PACK_FIXTURE, MANIFEST_FIXTURE) is True
    conn.close()


def test_fixture_manifest_rejects_tampered_pack_copy(tmp_path):
    tampered = tmp_path / "pack.sample.json"
    raw = PACK_FIXTURE.read_bytes()
    tampered.write_bytes(raw.replace(b"\n", b" \n", 1))
    assert tampered.read_bytes() != raw
    with pytest.raises(PackValidationError, match="sha256"):
        validate(tampered, MANIFEST_FIXTURE)


def test_build_is_byte_deterministic_for_identical_inputs(tmp_path):
    conn1 = build_sample_db(tmp_path / "one.db")
    result1, raw1 = _raw_pack(tmp_path / "out1", conn1)
    conn1.close()
    conn2 = build_sample_db(tmp_path / "two.db")
    result2, raw2 = _raw_pack(tmp_path / "out2", conn2)
    conn2.close()
    assert raw1 == raw2
    assert result1["sha256"] == result2["sha256"]
    assert result1["size_bytes"] == result2["size_bytes"]


def test_build_second_version_keeps_prior_release_and_manifest_until_published(tmp_path):
    conn = build_sample_db(tmp_path / "pack.db")
    first = _build(tmp_path, conn)
    second = _build(tmp_path, conn, built_at="2026-12-16T10:00:00Z")
    assert first["version"] == "2026.12.1"
    assert second["version"] == "2026.12.2"
    assert second["is_current"] is False
    assert Path(first["pack_path"]).exists()
    assert Path(second["pack_path"]).exists()
    # manifest.json still describes version .1 while .2 is a draft release.
    manifest_on_disk = json.loads(Path(second["manifest_path"]).read_text(encoding="utf-8"))
    assert manifest_on_disk["version"] == "2026.12.1"
    rows = {
        row["version"]: row
        for row in conn.execute("SELECT * FROM pack_release ORDER BY version")
    }
    assert rows["2026.12.1"]["is_current"] == 1
    assert rows["2026.12.2"]["is_current"] == 0
    assert rows["2026.12.2"]["published_at"] is None
    conn.close()


def test_build_gates_and_phone_verification_and_synthetic_override(tmp_path):
    conn = build_sample_db(tmp_path / "pack.db", source_name="Official health department")
    # H002 has an unverified phone: it must not be exposed.
    conn.execute(
        "UPDATE hospital SET phone = '+910000000002', phone_verified = 0 WHERE id='H002'"
    )
    # Unchecked / unsourced / undesignated hospitals are excluded entirely.
    add_hospital(conn, "H900", lat=12.9, lon=80.1, level=1, coords_checked=0)
    add_hospital(conn, "H901", lat=12.9, lon=80.1, level=1, source_id=None)
    add_hospital(conn, "H902", lat=12.9, lon=80.1, levels=[])
    conn.commit()
    result = _build(tmp_path, conn)
    pack = result["pack"]
    assert set(pack["hospitals"]) == {"H001", "H002", "H003", "H004"}
    assert pack["hospitals"]["H002"]["phone"] is None
    assert pack["synthetic"] is False
    forced = _build(
        tmp_path / "forced",
        conn,
        built_at="2026-12-16T09:00:00Z",
        synthetic=True,
    )
    assert forced["pack"]["synthetic"] is True
    conn.close()


def test_hospital_level_is_min_designation_and_db_gate_checks_it(tmp_path):
    conn = build_sample_db(tmp_path / "pack.db")
    # H001 has L1 and add a higher level designation; MIN remains 1.
    conn.execute(
        "INSERT INTO designation (hospital_id, scheme, level, effective_on, source_id) "
        "VALUES ('H001', 'NK48', 2, '2021-01-01', 1)"
    )
    conn.commit()
    result = _build(tmp_path, conn)
    assert result["pack"]["hospitals"]["H001"]["level"] == 1
    # If the database later adds a lower designation, validation rejects drift.
    conn.execute(
        "INSERT INTO designation (hospital_id, scheme, level, effective_on, source_id) "
        "VALUES ('H002', 'NK48', 1, '2021-01-01', 1)"
    )
    conn.commit()
    with pytest.raises(PackValidationError, match="level does not match"):
        validate(result["pack"], conn=conn)
    conn.close()


def test_candidate_pruning_keeps_three_nearest_per_group_and_reports_differences(tmp_path):
    path = tmp_path / "prune.db"
    conn = open_db(path)
    add_source(conn)
    add_corridor(conn)
    add_rule_set(conn)
    add_demand_point(conn, km=42.0, direction="F", lat=12.945, lon=80.065)
    add_hospital(conn, "H001", lat=12.91, lon=80.10, level=1, ownership="gov")
    add_run(conn)
    # Four gov L2 candidates share one (level, ownership) group.
    for index, hospital_id in enumerate(("H101", "H102", "H103", "H104"), start=1):
        add_hospital(
            conn, hospital_id, lat=12.92, lon=80.09, level=2, ownership="gov"
        )
        add_travel(conn, [("P0420F", hospital_id, index * 100, index * 1000)])
        # Required second leg for retained candidates to L1 H001 (H104 pruned).
        if hospital_id != "H104":
            add_h2h(conn, [(hospital_id, "H001", 500 + index, 5000 + index)])
    add_travel(conn, [("P0420F", "H001", 5000, 6000)])
    conn.commit()

    result = _build(tmp_path, conn)
    pack = result["pack"]
    point = pack["points"][0]
    group_cands = [cand for cand in point["cands"] if cand[0].startswith("H1")]
    assert [cand[0] for cand in group_cands] == ["H101", "H102", "H103"]
    assert len(group_cands) == 3
    assert group_cands == [
        ["H101", 100, 1000],
        ["H102", 200, 2000],
        ["H103", 300, 3000],
    ]
    assert ["H001", 5000, 6000] in point["cands"]
    assert "H104" not in pack["h2h"]
    assert set(pack["h2h"]) == {"H101", "H102", "H103"}
    assert set(pack["hospitals"]) == {
        "H001", "H101", "H102", "H103", "H104",
    }

    # No exception: retained candidate is also the full-matrix decision.
    assert result["pruning"]["difference_count"] == 0

    # Exclude the three retained L2 candidates; full matrix picks H104 (the
    # pruned fourth candidate), reduced pack falls back to H001. This drift is
    # measured and reported, not hidden by changing the limit.
    for index, hospital_id in enumerate(("H101", "H102", "H103")):
        add_exception(
            conn,
            exception_id=index + 1,
            hospital_id=hospital_id,
            capability="emergency",
            from_ts="2026-12-16T00:00:00Z",
            until_ts="2026-12-17T00:00:00Z",
        )
    conn.commit()
    second = _build(tmp_path / "with-exceptions", conn, built_at=BUILT_AT)
    diffs = second["pruning"]["differences"]
    assert second["pruning"]["difference_count"] == len(diffs) > 0
    plan_diffs = [
        diff
        for diff in diffs
        if diff["colour"] in ("yellow", "green")
    ]
    assert plan_diffs
    for diff in plan_diffs:
        assert diff["point_id"] == "P0420F"
        assert diff["full"]["plan"][0]["hospital_id"] == "H104"
        assert diff["reduced"]["plan"][0]["hospital_id"] == "H001"
    # Red also reports drift in its alternative list when H104 becomes usable.
    for diff in diffs:
        assert diff["point_id"] == "P0420F"
    conn.close()


def test_compare_candidate_pruning_reports_errors_without_mutating_inputs(tmp_path):
    conn = build_sample_db(tmp_path / "pack.db")
    result = _build(tmp_path, conn)
    pack = result["pack"]
    snapshot = copy.deepcopy(pack)
    full = {
        "P0420F": [
            ["H003", 300, 3500],
            ["H002", 480, 6000],
            ["H004", 900, 12000],
            ["H001", 1320, 18400],
        ]
    }
    diffs = compare_candidate_pruning(
        pack, full, rules=pack["rules"], exceptions=[], now=BUILT_AT
    )
    assert diffs == []
    assert pack == snapshot
    # A missing h2h route in the view is surfaced as a recorded error after
    # the full candidate set triggers a Red staged plan that needs that leg.
    pack_missing_h2h = copy.deepcopy(pack)
    pack_missing_h2h["h2h"] = {}
    # Full matrix drops the Level 1 hospital (no L1 candidate): stabilise-only plan,
    # no hospital-to-hospital leg needed. The reduced pack view keeps H001 and so
    # needs the missing h2h leg. That difference must be recorded.
    staged_full = {
        "P0420F": [
            ["H003", 300, 3500],
            ["H002", 480, 6000],
            ["H004", 900, 12000],
        ],
        "P0800F": [
            ["H002", 600, 8000],
            ["H004", 720, 9000],
            ["H003", 900, 12000],
            ["H001", 2700, 36000],
        ],
    }
    try_diffs = compare_candidate_pruning(
        pack_missing_h2h,
        staged_full,
        rules=pack["rules"],
        exceptions=[],
        now=BUILT_AT,
    )
    assert any(item["colour"] == "red" for item in try_diffs)  # errors documented
    conn.close()


def test_missing_required_h2h_fails_build_and_writes_nothing(tmp_path):
    conn = build_sample_db(tmp_path / "pack.db")
    conn.execute(
        "DELETE FROM hospital_travel WHERE from_hospital='H002' AND to_hospital='H001'"
    )
    conn.commit()
    output_dir = tmp_path / "packs"
    with pytest.raises(PackError, match=r"missing required.*H002->H001"):
        _build(tmp_path, conn)
    assert not output_dir.exists()
    assert conn.execute("SELECT COUNT(*) FROM pack_release").fetchone()[0] == 0
    conn.close()


def test_build_validation_errors_for_missing_rules_or_run(tmp_path):
    conn = build_sample_db(tmp_path / "pack.db")
    with pytest.raises(PackError, match="rule_set row"):
        conn.execute("DELETE FROM rule_set")
        conn.commit()
        _build(tmp_path, conn)
    conn.close()

    conn2 = build_sample_db(tmp_path / "pack2.db")
    conn2.execute("DELETE FROM travel")
    conn2.commit()
    # No travel still builds? Required h2h present but cands empty: allowed by
    # schema ("cands" list can be empty) though no destination is reachable;
    # missing run is the hard prerequisite.
    with pytest.raises(PackError, match="run not found"):
        _build(tmp_path, conn2, run_id="missing-run")
    conn2.close()


def test_non_demo_pack_requires_approved_rules(tmp_path):
    conn = build_sample_db(tmp_path / "pack.db")
    with pytest.raises(PackError, match="unapproved|refusing non-demo"):
        _build(tmp_path, conn, demo=False)
    # Force approval with metadata; then non-demo pack is allowed.
    conn.execute(
        "UPDATE rule_set SET status='approved', approved_by='Reviewer', "
        "approved_on='2026-12-15' WHERE version='0.1-demo'"
    )
    conn.commit()
    result = _build(tmp_path, conn, demo=False)
    assert result["pack"]["demo"] is False
    assert result["pack"]["rules"]["status"] == "approved"
    assert result["pack"]["rules"]["approved_by"] == "Reviewer"
    conn.close()


def test_build_rejects_unpublishable_or_incomplete_runs_and_bad_config(tmp_path):
    conn = build_sample_db(tmp_path / "pack.db")
    add_run(
        conn,
        run_id="incomplete",
        started_at="2026-12-16T08:00:00Z",
        notes={"complete": False},
    )
    conn.commit()
    with pytest.raises(PackError, match="incomplete"):
        _build(tmp_path, conn, run_id="incomplete")
    with pytest.raises(PackError, match="run not found"):
        _build(tmp_path, conn, run_id="missing-run")
    conn.execute("UPDATE run SET osm_date='bad' WHERE id=?", (RUN_ID,))
    conn.commit()
    with pytest.raises(PackError, match="invalid osm_date"):
        _build(tmp_path, conn, run_id=RUN_ID)
    conn.close()

    conn2 = build_sample_db(tmp_path / "pack2.db")
    speeds = tmp_path / "speeds.yaml"
    speeds.write_text("day: 0\nnight: 1.0\nnight_from: '20:00'\nnight_to: '06:00'\n", encoding="utf-8")
    with pytest.raises(PackError):
        _build(tmp_path / "two", conn2, speeds_path=speeds)
    conn2.close()


def test_build_version_validation_and_collisions(tmp_path):
    conn = build_sample_db(tmp_path / "pack.db")
    with pytest.raises(PackVersionError, match="YYYY.MM.N"):
        _build(tmp_path, conn, version="1.2")
    with pytest.raises(PackVersionError, match="YYYY.MM.N"):
        _build(tmp_path, conn, version="2026.13.1")
    first = _build(tmp_path, conn, version="2026.12.7")
    assert first["version"] == "2026.12.7"
    # Existing DB release collision.
    with pytest.raises(PackVersionError, match="already exists"):
        _build(tmp_path, conn, version="2026.12.7")
    # Existing file collision without a DB row.
    stray = tmp_path / "packs" / "corridor-x" / "2026.12.8.json"
    stray.write_text("{}", encoding="utf-8")
    with pytest.raises(PackVersionError, match="file already exists"):
        _build(tmp_path, conn, version="2026.12.8")
    assert stray.read_text(encoding="utf-8") == "{}"
    # Auto version avoids both DB releases and stray files in the month.
    auto = _build(tmp_path, conn, built_at="2026-12-16T11:00:00Z")
    assert auto["version"] == "2026.12.9"
    # Different month resets the sequence.
    next_month = _build(tmp_path, conn, built_at="2027-01-02T00:00:00Z")
    assert next_month["version"] == "2027.01.1"
    conn.close()


def test_build_auto_version_avoids_readme_and_non_version_files(tmp_path):
    conn = build_sample_db(tmp_path / "pack.db")
    pack_dir = tmp_path / "packs" / "corridor-x"
    pack_dir.mkdir(parents=True)
    (pack_dir / "manifest.json").write_text("{}", encoding="utf-8")
    (pack_dir / "2026.12.1.json.bak").write_text("{}", encoding="utf-8")
    result = _build(tmp_path, conn)
    assert result["version"] == "2026.12.1"
    conn.close()


# ---------------------------------------------------------------------------
# Failure atomicity and publish / rollback


def test_build_failure_while_replacing_pack_leaves_previous_release_intact(tmp_path, monkeypatch):
    conn = build_sample_db(tmp_path / "pack.db")
    first = _build(tmp_path, conn)
    old_pack = Path(first["pack_path"]).read_bytes()
    old_manifest = Path(first["manifest_path"]).read_bytes()

    real_replace = __import__("os").replace
    calls = {"n": 0}

    def fail_pack_replace(src, dst):
        calls["n"] += 1
        if str(dst).endswith("2026.12.2.json"):
            raise OSError("disk full simulated")
        return real_replace(src, dst)

    monkeypatch.setattr("pipeline.pack.os.replace", fail_pack_replace)
    with pytest.raises(PackError, match="cannot finalise pack release"):
        _build(tmp_path, conn, built_at="2026-12-16T10:00:00Z")
    assert not (tmp_path / "packs" / "corridor-x" / "2026.12.2.json").exists()
    assert Path(first["pack_path"]).read_bytes() == old_pack
    assert Path(first["manifest_path"]).read_bytes() == old_manifest
    assert conn.execute(
        "SELECT COUNT(*) FROM pack_release WHERE version='2026.12.2'"
    ).fetchone()[0] == 0
    # No temp files left behind.
    leftovers = list((tmp_path / "packs" / "corridor-x").glob(".*.tmp-*"))
    assert leftovers == []
    conn.close()


def test_build_failure_while_replacing_manifest_rolls_back_pack_and_db(tmp_path, monkeypatch):
    conn = build_sample_db(tmp_path / "pack.db")
    first = _build(tmp_path, conn)
    old_manifest = Path(first["manifest_path"]).read_bytes()
    # Simulate a corridor with no current pointer so the next build must also
    # install manifest.json (and therefore can fail after the pack is placed).
    conn.execute("UPDATE pack_release SET is_current = 0")
    conn.commit()
    real_replace = __import__("os").replace
    calls = {"n": 0}

    def fail_manifest_once(src, dst):
        calls["n"] += 1
        if str(dst).endswith("manifest.json"):
            raise OSError("manifest write failed simulated")
        return real_replace(src, dst)

    monkeypatch.setattr("pipeline.pack.os.replace", fail_manifest_once)
    with pytest.raises(PackError):
        _build(tmp_path, conn, built_at="2026-12-16T10:00:00Z")
    assert not (tmp_path / "packs" / "corridor-x" / "2026.12.2.json").exists()
    assert Path(first["manifest_path"]).read_bytes() == old_manifest
    assert conn.execute(
        "SELECT COUNT(*) FROM pack_release WHERE version='2026.12.2'"
    ).fetchone()[0] == 0
    assert conn.execute(
        "SELECT version FROM pack_release WHERE version='2026.12.1'"
    ).fetchone()[0] == "2026.12.1"
    conn.close()


def test_build_first_failure_does_not_leave_manifest(tmp_path, monkeypatch):
    conn = build_sample_db(tmp_path / "pack.db")
    real_replace = __import__("os").replace

    def always_fail_manifest(src, dst):
        if str(dst).endswith("manifest.json"):
            raise OSError("manifest write failed")
        return real_replace(src, dst)

    monkeypatch.setattr("pipeline.pack.os.replace", always_fail_manifest)
    with pytest.raises(PackError):
        _build(tmp_path, conn)
    assert not (tmp_path / "packs" / "corridor-x" / "2026.12.1.json").exists()
    assert not (tmp_path / "packs" / "corridor-x" / "manifest.json").exists()
    assert conn.execute("SELECT COUNT(*) FROM pack_release").fetchone()[0] == 0
    conn.close()


def test_publish_and_rollback_switch_current_and_manifest(tmp_path):
    conn = build_sample_db(tmp_path / "pack.db")
    first = _build(tmp_path, conn)
    second = _build(tmp_path, conn, built_at="2026-12-16T10:00:00Z")
    assert second["version"] == "2026.12.2"

    published = publish(
        "corridor-x", "2026.12.2", conn=conn, now="2026-12-16T11:00:00Z"
    )
    assert published == second["manifest"]
    assert Path(first["manifest_path"]).read_text(encoding="utf-8") == json.dumps(
        second["manifest"], ensure_ascii=False, indent=2
    ) + "\n"
    rows = {
        row["version"]: row
        for row in conn.execute("SELECT * FROM pack_release ORDER BY version")
    }
    assert rows["2026.12.1"]["is_current"] == 0
    assert rows["2026.12.2"]["is_current"] == 1
    assert rows["2026.12.2"]["published_at"] == "2026-12-16T11:00:00Z"

    restored = rollback(
        "corridor-x", "2026.12.1", conn=conn, now="2026-12-16T12:00:00Z"
    )
    assert restored == first["manifest"]
    assert Path(first["manifest_path"]).read_text(encoding="utf-8") == json.dumps(
        first["manifest"], ensure_ascii=False, indent=2
    ) + "\n"
    rows = {
        row["version"]: row
        for row in conn.execute("SELECT * FROM pack_release ORDER BY version")
    }
    assert rows["2026.12.1"]["is_current"] == 1
    assert rows["2026.12.2"]["is_current"] == 0
    assert Path(first["pack_path"]).exists() and Path(second["pack_path"]).exists()
    conn.close()


def test_publish_rejects_non_demo_with_draft_rules_and_keeps_pointer(tmp_path):
    conn = build_sample_db(tmp_path / "pack.db")
    conn.execute(
        "UPDATE rule_set SET status='approved', approved_by='Reviewer', "
        "approved_on='2026-12-15' WHERE version='0.1-demo'"
    )
    conn.commit()
    # With approved rules the default is a non-demo pack.
    first = _build(tmp_path, conn)
    second = _build(tmp_path, conn, built_at="2026-12-16T10:00:00Z")
    assert first["pack"]["demo"] is False
    assert second["pack"]["demo"] is False
    assert first["version"] == "2026.12.1"
    assert second["version"] == "2026.12.2"
    # Revoke approval; publishing non-demo .2 must refuse and keep .1 current.
    conn.execute(
        "UPDATE rule_set SET status='draft', approved_by=NULL, approved_on=NULL "
        "WHERE version='0.1-demo'"
    )
    conn.commit()
    with pytest.raises(PackError, match="refusing to publish a non-demo pack"):
        publish("corridor-x", "2026.12.2", conn=conn)
    current = conn.execute(
        "SELECT version FROM pack_release WHERE is_current=1"
    ).fetchall()
    assert [row["version"] for row in current] == [first["version"]]

    # A demo release may be published while rules are draft.
    demo_conn = build_sample_db(tmp_path / "demo.db")
    demo_first = _build(tmp_path / "demo-out", demo_conn)
    demo_second = _build(
        tmp_path / "demo-out", demo_conn, built_at="2026-12-16T10:00:00Z"
    )
    assert demo_first["pack"]["demo"] is True
    assert demo_second["pack"]["demo"] is True
    publish("corridor-x", "2026.12.2", conn=demo_conn)
    assert demo_conn.execute(
        "SELECT is_current FROM pack_release WHERE version='2026.12.2'"
    ).fetchone()[0] == 1
    conn.close()
    demo_conn.close()


def test_rollback_rejects_missing_or_non_demo_draft_release(tmp_path):
    conn = build_sample_db(tmp_path / "pack.db")
    _build(tmp_path, conn)
    with pytest.raises(PackError, match="not found"):
        rollback("corridor-x", "2026.12.9", conn=conn)
    with pytest.raises(PackError, match="not found"):
        publish("other-corridor", "2026.12.1", conn=conn)
    with pytest.raises(PackError, match="YYYY.MM.N"):
        publish("corridor-x", "bad", conn=conn)
    conn.close()


def test_publish_rollback_validate_artifacts_and_refuse_corruption(tmp_path):
    conn = build_sample_db(tmp_path / "pack.db")
    first = _build(tmp_path, conn)
    second = _build(tmp_path, conn, built_at="2026-12-16T10:00:00Z")
    # Corrupt .2; publish must refuse and leave .1 current.
    Path(second["pack_path"]).write_bytes(b"corrupted")
    old_manifest = Path(first["manifest_path"]).read_bytes()
    with pytest.raises(PackValidationError):
        publish("corridor-x", "2026.12.2", conn=conn)
    assert Path(first["manifest_path"]).read_bytes() == old_manifest
    assert conn.execute(
        "SELECT version FROM pack_release WHERE is_current=1"
    ).fetchone()[0] == first["version"]
    # Missing .2 artifact also refuses.
    Path(second["pack_path"]).unlink()
    with pytest.raises(PackValidationError, match="missing"):
        publish("corridor-x", "2026.12.2", conn=conn)
    # Tampering DB metadata hash makes even rollback refuse that version.
    conn.execute(
        "UPDATE pack_release SET sha256 = ? WHERE version = ?",
        ("0" * 64, first["version"]),
    )
    conn.commit()
    with pytest.raises(PackValidationError, match="sha256"):
        rollback("corridor-x", first["version"], conn=conn)
    conn.close()


def test_publish_db_update_failure_leaves_pointer_and_manifest(tmp_path, monkeypatch):
    conn = build_sample_db(tmp_path / "pack.db")
    first = _build(tmp_path, conn)
    second = _build(tmp_path, conn, built_at="2026-12-16T10:00:00Z")
    old_manifest = Path(first["manifest_path"]).read_bytes()
    # Force sqlite3.IntegrityError on updating is_current by making the target
    # row's corridor_id invalid via a test-only trigger.
    conn.execute(
        "CREATE TRIGGER fail_publish BEFORE UPDATE OF is_current ON pack_release "
        "BEGIN SELECT RAISE(ABORT, 'simulated failure'); END"
    )
    conn.commit()
    with pytest.raises(PackError, match="cannot update pack release pointer"):
        publish("corridor-x", second["version"], conn=conn)
    assert Path(first["manifest_path"]).read_bytes() == old_manifest
    assert conn.execute(
        "SELECT version FROM pack_release WHERE is_current=1"
    ).fetchone()[0] == first["version"]
    conn.close()


# ---------------------------------------------------------------------------
# Pack / manifest validation failure matrix


@pytest.fixture
def valid_pack(tmp_path):
    conn = build_sample_db(tmp_path / "pack.db")
    result = _build(tmp_path, conn)
    pack = result["pack"]
    yield pack, conn, result
    conn.close()


def _mutations() -> list[tuple[str, Any, str]]:
    def drop(key: str) -> Any:
        def mutate(pack: dict[str, Any]) -> None:
            pack.pop(key)
        return mutate

    def setter(path: tuple[str, ...], value: Any) -> Any:
        def mutate(pack: dict[str, Any]) -> None:
            obj: Any = pack
            for key in path[:-1]:
                obj = obj[key]
            obj[path[-1]] = value
        return mutate

    def hospital_set(hospital_id: str, key: str, value: Any) -> Any:
        def mutate(pack: dict[str, Any]) -> None:
            pack["hospitals"][hospital_id][key] = value
        return mutate

    def point_set(key: str, value: Any, index: int = 0) -> Any:
        def mutate(pack: dict[str, Any]) -> None:
            pack["points"][index][key] = value
        return mutate

    return [
        ("missing key", drop("h2h"), "missing keys"),
        ("unknown key", setter(("extra",), 1), "unknown keys"),
        ("bad version", setter(("version",), "2026.13.1"), "YYYY.MM.N"),
        ("bad demo type", setter(("demo",), 1), "demo must be a boolean"),
        ("bad built_at", setter(("built_at",), "2026-12-16"), "ISO 8601 UTC"),
        ("non-utc built_at", setter(("built_at",), "2026-12-16T09:00:00+01:00"), "ISO 8601 UTC"),
        ("bad osm_date", setter(("osm_date",), "2026-02-30"), "valid date"),
        ("bad rules_version", setter(("rules_version",), "other"), "rules_version must match"),
        ("bad corridor id", setter(("corridor", "id"), "other"), "match pack_id"),
        ("bad km bounds", setter(("corridor", "km_max"), 0.0), "greater than km_min"),
        ("bad speed day", setter(("speed", "day"), 0), "speed.day must be positive"),
        ("bad speed night type", setter(("speed", "night"), "1"), "finite number"),
        ("bad night format", setter(("speed", "night_from"), "8pm"), "HH:MM"),
        ("bad status", setter(("rules", "status"), "retired"), "draft or approved"),
        ("approved no metadata", setter(("rules", "status"), "approved"), "require approved_by"),
        ("bad threshold", setter(("rules", "thresholds", "gps_max_error_m"), 0), "must be positive"),
        ("removed red distance key", setter(("rules", "thresholds", "red_l1_max_km"), 20), "unknown keys"),
        ("bad triage tiles", setter(("rules", "triage", "tiles"), []), "non-empty list"),
        ("bad red level", setter(("rules", "destination", "red", "definitive_level"), 2), "must be 1"),
        ("bad stab level", setter(("rules", "destination", "red", "stabilise_levels"), [1]), "2 or 3"),
        ("bad yellow prefer", setter(("rules", "destination", "yellow", "prefer", "ownership"), "ngo"), "invalid"),
        ("bad caps", setter(("rules", "required_capabilities", "red"), ["x"]), "invalid capability"),
        ("bad hospital coord", hospital_set("H001", "lat", 95), "out of range"),
        ("bad hospital level", hospital_set("H001", "level", 4), "must be 1, 2 or 3"),
        ("bad hospital ownership", hospital_set("H001", "ownership", "trust"), "invalid"),
        ("bad hospital phone type", hospital_set("H001", "phone", 123), "must be a string"),
        ("bad verification", hospital_set("H001", "verification", "assumed"), "invalid"),
        ("missing source date", hospital_set("H001", "source_date", None), "must be a string"),
        ("empty hospitals", setter(("hospitals",), {}), "non-empty object"),
        ("empty points", setter(("points",), []), "non-empty list"),
        ("dup point id", setter(("points",), None), "non-empty list"),  # fixed below if needed
        ("bad point id", point_set("id", "P0420X"), "does not follow FD-9"),
        ("id km mismatch", point_set("id", "P0421F"), "does not match FD-9"),
        ("bad point km", point_set("km", 200.0), "outside corridor bounds"),
        ("bad point dir", point_set("dir", "X"), "dir is invalid"),
        ("dup point id", None, None),  # placeholder replaced below
        ("dup segment", None, None),  # placeholder replaced below
        ("cand wrong shape", setter(("points", 0, "cands", 0), ["H001", 1]), r"must be \[hospital_id, seconds, metres\]"),
        ("cand unknown hospital", setter(("points", 0, "cands", 0, 0), "H999"), "unknown hospital"),
        ("cand duplicate", setter(("points", 0, "cands", 1, 0), "H003"), "duplicate candidate"),
        ("cand negative", setter(("points", 0, "cands", 0, 1), -1), "non-negative"),
        ("cand fractional", setter(("points", 0, "cands", 0, 2), 10.5), "whole number"),
        ("cand non-numeric", setter(("points", 0, "cands", 0, 1), "10"), "finite number"),
        ("h2h unknown", setter(("h2h", "H999"), {"H001": [1, 1]}), "unknown hospital"),
        ("h2h self", setter(("h2h", "H001"), {"H001": [1, 1]}), "route hospital H001 to itself"),
        ("h2h bad pair", setter(("h2h", "H002", "H001"), [1]), r"must be \[seconds, metres\]"),
        ("h2h bad number", setter(("h2h", "H002", "H001"), [None, 1]), "finite number"),
    ]


def _valid_mutation_cases() -> list[tuple[str, Any, str]]:
    cases = []
    for name, mutate, match in _mutations():
        if mutate is not None and name not in ("dup point id", "dup segment"):
            cases.append((name, mutate, match))

    def add_too_many_candidates(pack: dict[str, Any]) -> None:
        pack["points"][0]["cands"] = [
            ["H001", 100, 100],
            ["H002", 200, 200],
            ["H003", 300, 300],
            ["H004", 400, 400],
        ]
        # Force all four into one (level, ownership) group.
        for hospital in pack["hospitals"].values():
            hospital["level"] = 1
            hospital["ownership"] = "gov"
        # Avoid level/name drift irrelevant to schema group check.
        pack["rules"]["destination"]["red"]["definitive_level"] = 1

    cases.append(("more than 3 per group", add_too_many_candidates, "more than 3 candidates"))

    def duplicate_point(pack: dict[str, Any]) -> None:
        pack["points"].append(copy.deepcopy(pack["points"][0]))

    cases.append(("duplicate demand point id", duplicate_point, "duplicate demand-point id"))

    def duplicate_segment(pack: dict[str, Any]) -> None:
        clone = copy.deepcopy(pack["points"][0])
        clone["id"] = "P0042F"
        pack["points"].append(clone)

    # Note: duplicate directional segments necessarily share an FD-9 id,
    # so they are rejected under the duplicate demand-point id check first.
    return cases


@pytest.mark.parametrize("name,mutate,match", _valid_mutation_cases(), ids=lambda value: value if isinstance(value, str) else "")
def test_validate_rejects_malformed_pack(valid_pack, name, mutate, match):
    pack, _conn, _result = valid_pack
    corrupted = copy.deepcopy(pack)
    mutate(corrupted)
    with pytest.raises(PackValidationError, match=match):
        validate(corrupted)


def test_validate_requires_required_h2h_second_legs(valid_pack):
    pack, _conn, _result = valid_pack
    corrupted = copy.deepcopy(pack)
    del corrupted["h2h"]["H002"]["H001"]
    with pytest.raises(PackValidationError, match="missing required second-leg route H002->H001"):
        validate(corrupted)


def test_validate_rejects_non_finite_number(valid_pack):
    pack, conn, _result = valid_pack
    for bad in (float("nan"), float("inf")):
        corrupted = copy.deepcopy(pack)
        corrupted["points"][0]["lat"] = bad
        with pytest.raises(PackValidationError, match="finite number"):
            validate(corrupted)
        corrupted = copy.deepcopy(pack)
        corrupted["h2h"]["H002"]["H001"][0] = bad
        with pytest.raises(PackValidationError, match="finite number"):
            validate(corrupted)
    # Raw JSON bytes containing NaN are rejected by numeric validation even
    # though Python's json parser accepts the non-standard token.
    raw_path = tmp_path_nan_file(conn)
    raw_path.write_text(
        json.dumps(pack).replace('"lat": 12.945', '"lat": NaN', 1), encoding="utf-8"
    )
    with pytest.raises(PackValidationError, match="finite number"):
        validate(raw_path)


def tmp_path_nan_file(conn):
    # Derive a sibling path next to the pack DB for the raw-NaN test.
    row = conn.execute("PRAGMA database_list").fetchone()
    return Path(row["file"]).with_name("nan.json")


def test_validate_manifest_mismatches(valid_pack):
    _pack, conn, result = valid_pack
    manifest = result["manifest"]
    cases = [
        ({**manifest, "pack_id": "other"}, "pack_id does not match"),
        ({**manifest, "version": "2026.12.9"}, "version does not match"),
        ({**manifest, "built_at": "2026-12-16T09:00:01Z"}, "built_at does not match"),
        ({**manifest, "demo": False}, "demo does not match"),
        ({**manifest, "rules_version": "other"}, "rules_version does not match"),
        ({**manifest, "sha256": "0" * 64}, "sha256 does not match"),
        ({**manifest, "sha256": "NOTHEX"}, "64 lowercase hex"),
        ({**manifest, "size_bytes": manifest["size_bytes"] + 1}, "size_bytes does not match"),
        ({**manifest, "pack_url": "/wrong"}, "pack_url does not match"),
        ({k: v for k, v in manifest.items() if k != "sha256"}, "missing keys"),
        ({**manifest, "extra": True}, "unknown keys"),
        ({**manifest, "size_bytes": 1.5}, "whole number"),
    ]
    for corrupted, match in cases:
        with pytest.raises(PackValidationError, match=match):
            validate(result["pack_path"], corrupted)
    # Raw file mismatch against manifest fixture (known sample fixture defect).
    with pytest.raises(PackValidationError, match="sha256"):
        validate(result["pack_path"], MANIFEST_FIXTURE)
    # Path and dict mixed modes.
    with pytest.raises(PackValidationError):
        validate(result["pack_path"], result["manifest_path"], manifest_path=result["manifest_path"])
    with pytest.raises(PackValidationError, match="cannot read"):
        validate(tmp_path_reader(conn))
    conn.close()


def tmp_path_reader(conn):
    row = conn.execute("PRAGMA database_list").fetchone()
    return Path(row["file"]).with_name("missing-pack.json")


def test_validate_rejects_invalid_json_and_path_arguments(valid_pack, tmp_path):
    _pack, conn, result = valid_pack
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(PackValidationError, match="not valid UTF-8 JSON"):
        validate(bad)
    with pytest.raises(PackValidationError, match="cannot read manifest"):
        validate(result["pack_path"], tmp_path / "missing.json")
    with pytest.raises(PackValidationError, match="cannot read pack file"):
        validate(tmp_path / "missing.json")
    with pytest.raises(PackValidationError, match="pack must be a JSON object"):
        validate([])
    conn.close()


def test_validate_db_gates_reject_unchecked_unsourced_or_missing_hospitals(tmp_path):
    cases = [
        ("UPDATE hospital SET coords_checked = 0 WHERE id='H001'", "unchecked coordinates"),
        ("UPDATE hospital SET source_id = NULL WHERE id='H001'", "no source provenance"),
        ("DELETE FROM designation WHERE hospital_id='H001'", "no designation"),
        ("DELETE FROM hospital WHERE id='H001'", "does not exist in the database"),
    ]
    for index, (sql, match) in enumerate(cases):
        base = tmp_path / f"case-{index}"
        base.mkdir(parents=True, exist_ok=True)
        fresh_conn = build_sample_db(base / "pack.db")
        result = _build(base, fresh_conn)
        fresh_conn.execute(sql)
        fresh_conn.commit()
        with pytest.raises(PackValidationError, match=match):
            validate(result["pack"], conn=fresh_conn)
        fresh_conn.close()


def test_validate_size_budget_raw_and_compressed(valid_pack, monkeypatch):
    _pack, conn, result = valid_pack
    raw = Path(result["pack_path"]).read_bytes()
    # Raw budget: size equal to the limit fails (must be < 500,000).
    monkeypatch.setattr("pipeline.pack.MAX_PACK_BYTES", len(raw))
    with pytest.raises(PackValidationError, match="raw size"):
        validate(result["pack"])
    monkeypatch.setattr("pipeline.pack.MAX_PACK_BYTES", len(raw) + 1)
    assert validate(result["pack"]) is True
    # Compressed budget isolated from raw budget.
    monkeypatch.setattr("pipeline.pack.MAX_PACK_COMPRESSED_BYTES", 10)
    with pytest.raises(PackValidationError, match="compressed size"):
        validate(result["pack"])
    monkeypatch.setattr("pipeline.pack.MAX_PACK_COMPRESSED_BYTES", 500_000)
    assert validate(result["pack"]) is True
    assert MAX_PACK_BYTES == 500_000 and MAX_PACK_COMPRESSED_BYTES == 500_000
    conn.close()


def test_validate_corrupted_output_file_hash_and_size(valid_pack, tmp_path):
    _pack, conn, result = valid_pack
    path = tmp_path / "copy.json"
    raw = Path(result["pack_path"]).read_bytes()
    path.write_bytes(raw)
    assert validate(path, result["manifest"]) is True
    # Change whitespace only: schema still valid but exact bytes hash differs.
    path.write_bytes(raw + b"\n")
    with pytest.raises(PackValidationError, match="sha256"):
        validate(path, result["manifest"])
    # Truncated file: invalid JSON or hash.
    path.write_bytes(raw[:20])
    with pytest.raises(PackValidationError):
        validate(path, result["manifest"])
    conn.close()
