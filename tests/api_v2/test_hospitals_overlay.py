"""Tests for the enrichment overlay on /v2/hospitals and /v2/health.

Synthetic overlay only, built in tmp_path with the producer script. The app runs in mock mode, so hospital ids come
from the synthetic scenario fixtures. The real overlay file is never read here.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import os
import sqlite3
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from api.v2 import install
from api.v2.config import ConfigError, V2Settings, load_settings
from api.v2.dependencies import V2Services
from api.v2.enrichment import BASE_FIELDS
from api.v2.routes.health import health_payload

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "contracts" / "v2" / "fixtures"
DOMAIN = json.loads((ROOT / "contracts" / "v2" / "domain.schema.json").read_text(encoding="utf-8"))
DATASET = "statewide-001"
CHENNAI = {"lat": 13.0827, "lon": 80.2707}
UNREACHABLE = "SYN-H-E"
HOSPITAL_IDS = [s["hospital"]["hospital_id"] for s in json.loads(
    (FIXTURES / "scenarios.synthetic.json").read_text(encoding="utf-8"))["scenarios"]]
HEALTHY = next(h for h in HOSPITAL_IDS if h != UNREACHABLE)


def assert_contract(name: str, body: dict) -> None:
    schema = {"$defs": DOMAIN["$defs"], "$ref": f"#/$defs/{name}"}
    Draft202012Validator(schema, format_checker=FormatChecker()).validate(body)


def _producer():
    spec = importlib.util.spec_from_file_location(
        "load_enrichment_overlay", ROOT / "scripts" / "v2" / "load_enrichment_overlay.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _write(path: Path, rows: list[dict[str, str]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _build_overlay(tmp_path: Path, attached_id: str, ambiguous_id: str, release_db: Path | None = None) -> Path:
    """attached_id has one matched documented fact. ambiguous_id has only ambiguous evidence.

    Without release_db, a stand-in release database is built in tmp_path. Its nk48 external ids link OV-1 and OV-2.
    """
    enriched = tmp_path / "enriched"
    enriched.mkdir(parents=True)
    enrich_fields = [
        "hospital_id", "nk48_source_row", "ct_centre_2021_22", "mri_centre_2021_22", "ct_128_slice_2021_22",
        "directory_phone_2021_22", "operational_status", "emergency_phone",
    ]
    # Overlay ids link to the given release ids through the NK48 source row (1 and 2).
    _write(
        enriched / "Tamil_Nadu_Trauma_Care_Hospitals_Enriched.csv",
        [
            {k: "" for k in enrich_fields} | {"hospital_id": "OV-1", "nk48_source_row": "1"},
            {k: "" for k in enrich_fields} | {"hospital_id": "OV-2", "nk48_source_row": "2"},
        ],
        enrich_fields,
    )
    _write(
        enriched / "Capability_Evidence.csv",
        [
            {"hospital_id": "OV-1", "field": "ct_scanner_centre", "value": "listed",
             "status": "documented_directory", "source_id": "SYN_SRC", "source_period": "2021-22",
             "page": "p.1", "note": "synthetic"},
            {"hospital_id": "OV-2", "field": "mri_centre", "value": "listed",
             "status": "documented_directory", "source_id": "SYN_SRC", "source_period": "2021-22",
             "page": "p.2", "note": "synthetic"},
        ],
        ["hospital_id", "field", "value", "status", "source_id", "source_period", "page", "note"],
    )
    _write(
        enriched / "Hospital_Identity_Review.csv",
        [
            {"source_id": "SYN_SRC", "source_row": "1", "source_name": "Synthetic A", "decision": "matched_unambiguous",
             "candidate_hospital_id": "OV-1", "candidate_ids_considered": "OV-1", "top_score": "1.00",
             "merge_performed": "no"},
            {"source_id": "SYN_SRC", "source_row": "2", "source_name": "Synthetic B", "decision": "ambiguous_review",
             "candidate_hospital_id": "", "candidate_ids_considered": "OV-2", "top_score": "0.70",
             "merge_performed": "no"},
        ],
        ["source_id", "source_row", "source_name", "decision", "candidate_hospital_id",
         "candidate_ids_considered", "top_score", "merge_performed"],
    )
    _write(
        enriched / "Source_Registry.csv",
        [{"source_id": "SYN_SRC", "file": "synthetic.pdf", "sha256": "0" * 64, "bytes": "10",
          "licence_status": "permission_unresolved_local_only", "use_in_this_run": "extracted"}],
        ["source_id", "file", "sha256", "bytes", "licence_status", "use_in_this_run"],
    )
    if release_db is None:
        release_db = tmp_path / "release.db"
        con = sqlite3.connect(release_db)
        con.execute("CREATE TABLE v2_dataset_release (dataset_version TEXT)")
        con.execute("INSERT INTO v2_dataset_release VALUES (?)", (DATASET,))
        con.execute("CREATE TABLE v2_external_id (hospital_id TEXT, namespace TEXT, value TEXT)")
        con.executemany(
            "INSERT INTO v2_external_id VALUES (?, 'nk48_row_id', ?)",
            [(attached_id, "1"), (ambiguous_id, "2")],
        )
        con.commit()
        con.close()
    db = tmp_path / "overlay" / "overlay.sqlite"
    _producer().build_overlay(enriched, db, release_db=release_db)
    return db


def _client(settings: V2Settings) -> TestClient:
    app = FastAPI()
    install(app, settings)
    return TestClient(app)


@pytest.fixture()
def mock_ids() -> list[str]:
    """Hospital ids the mock directory returns near Chennai, in nearby order."""
    probe = _client(V2Settings()).post(
        "/v2/hospitals/nearby", json={"origin": CHENNAI, "limit": 5, "dataset_version": DATASET}
    ).json()
    ids = [h["hospital_id"] for h in probe["hospitals"]]
    assert len(ids) >= 2, "mock directory must return at least two hospitals near Chennai"
    return ids


@pytest.fixture()
def overlay_path(tmp_path: Path, mock_ids: list[str]) -> Path:
    # mock_ids[0] is attached (matched). mock_ids[1] has only ambiguous evidence.
    return _build_overlay(tmp_path, mock_ids[0], mock_ids[1])


@pytest.fixture()
def configured(overlay_path) -> TestClient:
    return _client(V2Settings(hospital_overlay_path=str(overlay_path)))


def _field(block: dict, hospital_id: str, name: str) -> dict:
    hospital = next(h for h in block["hospitals"] if h["hospital_id"] == hospital_id)
    return next(f for f in hospital["fields"] if f["field"] == name)


def test_not_configured_detail_is_release_only(tmp_path):
    client = _client(V2Settings())
    body = client.get(f"/v2/hospitals/{HEALTHY}").json()
    assert body["overlay"] is None
    assert_contract("hospitalDetailsResponse", body)


def test_not_configured_nearby_is_release_only():
    body = _client(V2Settings()).post(
        "/v2/hospitals/nearby", json={"origin": CHENNAI, "limit": 3, "dataset_version": DATASET}
    ).json()
    assert body["overlay"] is None
    assert_contract("nearbyResponse", body)


def test_missing_overlay_file_is_not_configured_not_a_crash(tmp_path):
    client = _client(V2Settings(hospital_overlay_path=str(tmp_path / "absent.sqlite")))
    response = client.get(f"/v2/hospitals/{HEALTHY}")
    assert response.status_code == 200
    assert response.json()["overlay"] is None
    assert_contract("hospitalDetailsResponse", response.json())


def test_corrupt_overlay_file_is_unavailable_and_responses_still_serve(tmp_path):
    bogus = tmp_path / "corrupt.sqlite"
    bogus.write_bytes(b"not a database" * 50)
    client = _client(V2Settings(hospital_overlay_path=str(bogus)))
    response = client.get(f"/v2/hospitals/{HEALTHY}")
    assert response.status_code == 200
    assert response.json()["overlay"] == {"state": "unavailable", "hospitals": []}
    assert_contract("hospitalDetailsResponse", response.json())


def test_detail_carries_per_field_evidence_labels(configured, mock_ids):
    attached = mock_ids[0]
    response = configured.get(f"/v2/hospitals/{attached}")
    assert response.status_code == 200
    body = response.json()
    assert_contract("hospitalDetailsResponse", body)
    block = body["overlay"]
    assert block["state"] == "configured"
    hospital = block["hospitals"][0]
    assert hospital["hospital_id"] == attached
    assert hospital["attached"] is True
    field = _field(block, attached, "ct_scanner_centre")
    assert field == {
        "field": "ct_scanner_centre",
        "value": "listed",
        "evidence_status": "documented_in_source",
        "source_ids": ["SYN_SRC"],
        "source_date": "2021-22",
        "redistribution": "unresolved",
    }


def test_unknown_fields_are_rendered_as_unknown_not_absent(configured):
    body = configured.get(f"/v2/hospitals/{HEALTHY}").json()
    fields = {f["field"]: f for f in body["overlay"]["hospitals"][0]["fields"]}
    for name in BASE_FIELDS:
        assert name in fields, f"{name} must be listed even when unknown"
    unknown = fields["emergency_phone"]
    assert unknown["evidence_status"] == "unknown"
    assert unknown["value"] is None
    assert unknown["source_ids"] == []
    assert unknown["redistribution"] == "unresolved"


def test_ambiguous_row_is_never_attached(overlay_path):
    ids = [h["hospital_id"] for h in _client(V2Settings()).post(
        "/v2/hospitals/nearby", json={"origin": CHENNAI, "limit": 5, "dataset_version": DATASET}
    ).json()["hospitals"]]
    ambiguous = ids[1]
    client = _client(V2Settings(hospital_overlay_path=str(overlay_path)))
    body = client.get(f"/v2/hospitals/{ambiguous}").json()
    assert_contract("hospitalDetailsResponse", body)
    hospital = body["overlay"]["hospitals"][0]
    assert hospital["attached"] is False
    for field in hospital["fields"]:
        assert field["evidence_status"] == "unknown"
        assert field["value"] is None


def test_nearby_attaches_overlay_per_returned_hospital(configured):
    response = configured.post("/v2/hospitals/nearby", json={"origin": CHENNAI, "limit": 5, "dataset_version": DATASET})
    body = response.json()
    assert_contract("nearbyResponse", body)
    returned = [h["hospital_id"] for h in body["hospitals"]]
    block = body["overlay"]
    assert block["state"] == "configured"
    assert [h["hospital_id"] for h in block["hospitals"]] == returned
    assert _field(block, returned[0], "ct_scanner_centre")["evidence_status"] == "documented_in_source"


def test_overlay_path_change_is_picked_up(overlay_path, mock_ids):
    client = _client(V2Settings(hospital_overlay_path=str(overlay_path)))
    url = f"/v2/hospitals/{mock_ids[0]}"
    assert client.get(url).json()["overlay"]["hospitals"][0]["attached"] is True
    con = sqlite3.connect(overlay_path)
    con.execute("DELETE FROM identity_review")
    con.execute("DELETE FROM capability_evidence")
    con.commit()
    con.close()
    st = overlay_path.stat()
    os.utime(overlay_path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    assert client.get(url).json()["overlay"]["hospitals"][0]["attached"] is False


def test_health_reports_overlay_state_in_real_mode_only():
    real_none = V2Settings(service_mode="real", database_url="sqlite:///x.db", hospital_overlay_path=None)
    payload = health_payload(real_none, V2Services(states={"database": "configured", "routing": "not_configured",
                                                          "voice": "not_configured"}))
    body = json.loads(payload.model_dump_json(exclude_unset=True))
    assert body["services"]["overlay"] == "not_configured"
    assert body["status"] == "degraded"  # never ready
    assert_contract("healthResponse", body)

    mock = V2Settings()
    client = _client(mock)
    assert client.get("/v2/health").json()["services"] == {"database": "mock", "routing": "mock", "voice": "mock"}


def test_health_overlay_configured_and_unavailable_states(tmp_path, overlay_path):
    services = V2Services(states={"database": "configured", "routing": "not_configured", "voice": "not_configured"})
    ok = health_payload(
        V2Settings(service_mode="real", database_url="sqlite:///x.db", hospital_overlay_path=str(overlay_path)),
        services,
    )
    assert ok.services.overlay == "configured"
    bogus = tmp_path / "bad.sqlite"
    bogus.write_bytes(b"x" * 200)
    bad = health_payload(
        V2Settings(service_mode="real", database_url="sqlite:///x.db", hospital_overlay_path=str(bogus)),
        services,
    )
    assert bad.services.overlay == "unavailable"
    assert bad.status == "unavailable"


def test_config_overlay_path_defaults_to_disabled(tmp_path):
    env = {"DATABASE_URL": "sqlite:///x.db", "SERVICE_MODE": "real"}
    assert load_settings(env).hospital_overlay_path is None
    assert load_settings(env | {"HOSPITAL_OVERLAY_PATH": "   "}).hospital_overlay_path is None


def test_config_overlay_relative_path_resolves_to_repo_root(tmp_path):
    from api.v2.config import REPO_ROOT

    env = {"DATABASE_URL": "sqlite:///x.db", "SERVICE_MODE": "real", "HOSPITAL_OVERLAY_PATH": "data/x/o.sqlite"}
    assert load_settings(env).hospital_overlay_path == str(REPO_ROOT / "data" / "x" / "o.sqlite")
    absolute = str(tmp_path / "o.sqlite")
    assert load_settings(env | {"HOSPITAL_OVERLAY_PATH": absolute}).hospital_overlay_path == absolute


def test_invalid_service_mode_is_still_rejected():
    with pytest.raises(ConfigError):
        load_settings({"DATABASE_URL": "sqlite:///x.db", "SERVICE_MODE": "bogus"})


def test_overlay_linked_to_another_release_is_unavailable_not_unknown(tmp_path, mock_ids):
    db = _build_overlay(tmp_path, mock_ids[0], mock_ids[1])
    con = sqlite3.connect(db)
    con.execute("UPDATE release_link SET release_dataset_version = 'demo-002'")
    con.commit()
    con.close()
    body = _client(V2Settings(hospital_overlay_path=str(db))).get(f"/v2/hospitals/{mock_ids[0]}").json()
    assert body["overlay"] == {"state": "unavailable", "hospitals": []}
    assert_contract("hospitalDetailsResponse", body)


# ---- real mode against an imported synthetic release -------------------------------------------
def test_real_mode_detail_and_health_with_overlay(tmp_path, monkeypatch):
    """Import a synthetic release, link the overlay to its hospital ids, and serve in real mode."""
    from release_builder import synthetic_release, write_release

    from api.v2.importer import import_release

    release_dir = write_release(tmp_path / "release-statewide-001", synthetic_release("statewide-001"))
    db = tmp_path / "golden-v2.db"
    result = import_release(release_dir, db)
    assert result.status == "activated"

    ids = [h["hospital_id"] for h in synthetic_release("statewide-001")["hospitals"]]
    attached_id, ambiguous_id = ids[0], ids[1]
    con = sqlite3.connect(db)
    con.executemany(
        "INSERT INTO v2_external_id (hospital_id, namespace, value) VALUES (?, 'nk48_row_id', ?)",
        [(attached_id, "1"), (ambiguous_id, "2")],
    )
    con.commit()
    con.close()
    overlay = _build_overlay(tmp_path / "ov", attached_id, ambiguous_id, release_db=db)

    for name in ("SERVICE_MODE", "DATABASE_URL", "OSRM_URL", "DEMO_MODE", "CORS_ORIGINS", "HOSPITAL_OVERLAY_PATH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SERVICE_MODE", "real")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db.as_posix()}")
    monkeypatch.setenv("OSRM_URL", "http://osrm.test:5000")
    monkeypatch.setenv("DEMO_MODE", "false")
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173")
    monkeypatch.setenv("HOSPITAL_OVERLAY_PATH", str(overlay))
    from api.v2.config import load_settings

    app = FastAPI()
    install(app, load_settings())
    client = TestClient(app)

    body = client.get(f"/v2/hospitals/{attached_id}").json()
    assert_contract("hospitalDetailsResponse", body)
    assert body["overlay"]["state"] == "configured"
    assert body["overlay"]["hospitals"][0]["attached"] is True
    assert _field(body["overlay"], attached_id, "ct_scanner_centre")["evidence_status"] == "documented_in_source"

    other = client.get(f"/v2/hospitals/{ambiguous_id}").json()
    assert other["overlay"]["hospitals"][0]["attached"] is False

    health = client.get("/v2/health").json()
    assert health["services"]["overlay"] == "configured"
    assert_contract("healthResponse", health)
