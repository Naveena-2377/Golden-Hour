"""Scenario e: enrichment overlay on and off, through the incident referral. Real release database.

The overlay is a tmp_path SQLite file with the tables the reader requires. It documents CT for the release hospital
nearest to the incident origin. With the overlay off that hospital stays unknown for CT and is not a candidate. With
the overlay on it becomes a candidate, with the overlay evidence ID shown. The release itself is never modified.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from tests.integration.support import create_incident, nearest_release_hospital

PATIENT = "P1"
CT = {"codes": ["ct"], "requirements_source": "user_selected"}
OVERLAY_SOURCE = "SRC-1"


def _build_overlay(path: Path, release_hospital_id: str) -> Path:
    con = sqlite3.connect(path)
    try:
        con.executescript(
            """
            CREATE TABLE release_link (hospital_id TEXT, release_hospital_id TEXT, release_dataset_version TEXT);
            CREATE TABLE identity_review (source_id TEXT, decision TEXT, candidate_hospital_id TEXT);
            CREATE TABLE capability_evidence (evidence_seq INTEGER PRIMARY KEY, hospital_id TEXT, field TEXT,
                                              value TEXT, status TEXT, source_id TEXT, source_period TEXT);
            CREATE TABLE source_registry (source_id TEXT PRIMARY KEY);
            CREATE TABLE hospital_enrichment (hospital_id TEXT PRIMARY KEY);
            """
        )
        con.execute("INSERT INTO release_link VALUES ('OVL-NEAR', ?, 'statewide-001')", (release_hospital_id,))
        con.execute("INSERT INTO identity_review VALUES (?, 'matched_unambiguous', 'OVL-NEAR')", (OVERLAY_SOURCE,))
        con.execute("INSERT INTO capability_evidence VALUES (1, 'OVL-NEAR', 'ct_scanner_centre', 'Available',"
                    " 'documented_directory', ?, '2026')", (OVERLAY_SOURCE,))
        con.execute("INSERT INTO source_registry VALUES (?)", (OVERLAY_SOURCE,))
        con.execute("INSERT INTO hospital_enrichment VALUES ('OVL-NEAR')")
        con.commit()
    finally:
        con.close()
    return path


def _referral(client: TestClient, iid: str) -> dict:
    response = client.post(f"/v2/incidents/{iid}/patients/{PATIENT}/referral", json={"care_requirements": CT})
    assert response.status_code == 200, response.text
    return response.json()["candidates"]["items"][0]["result"]


def test_overlay_off_keeps_the_hospital_unknown_for_ct(make_real_app, release_db):
    near = nearest_release_hospital(release_db)["hospital_id"]
    app, _ = make_real_app(store_name="incidents_off.db")
    client = TestClient(app)
    iid = create_incident(client)
    client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PATIENT, "age_group": "adult"})

    result = _referral(client, iid)
    assert result["care_requirements"] == CT
    assert near not in [c["hospital_id"] for c in result["candidates"]]
    exclusion = next(e for e in result["exclusions"] if e["hospital_id"] == near)
    assert exclusion["reasons"][0]["capability_code"] == "ct"
    assert exclusion["reasons"][0]["reason_code"] == "capability_unknown"  # unknown is not treated as absent
    assert client.get("/v2/health").json()["services"]["overlay"] == "not_configured"


def test_overlay_on_makes_the_hospital_a_candidate_with_its_evidence(make_real_app, release_db, tmp_path):
    near = nearest_release_hospital(release_db)["hospital_id"]
    overlay = _build_overlay(tmp_path / "overlay.db", near)
    app, _ = make_real_app(store_name="incidents_on.db", overlay_path=str(overlay))
    client = TestClient(app)
    assert client.get("/v2/health").json()["services"]["overlay"] == "configured"
    iid = create_incident(client)
    client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PATIENT, "age_group": "adult"})

    result = _referral(client, iid)
    assert result["clinical_rules"] == "not_approved"
    assert result["status"] == "professional_review_required"  # decision support only, no primary designated
    assert result["primary"] is None
    candidate = next(c for c in result["candidates"] if c["hospital_id"] == near)
    assert candidate["matched_capabilities"] == ["ct"]
    assert f"overlay:{OVERLAY_SOURCE}" in candidate["evidence_ids"]
    assert candidate["route"] is None or candidate["route"]["engine"] == "osrm"  # never a straight-line ETA

    # The overlay-evidenced candidate can now be chosen for the incident; it is a user pick, not an authorisation.
    chosen = client.post(f"/v2/incidents/{iid}/destination", json={"hospital_id": near, "selection": "candidate"})
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["destination"]["selection"] == "candidate"
    assert chosen.json()["destination"]["rank"] == "ranked"
    assert chosen.json()["destination"]["hospital_id"] == near


def test_overlay_off_refuses_the_same_hospital_as_a_candidate(make_real_app, release_db):
    near = nearest_release_hospital(release_db)["hospital_id"]
    app, _ = make_real_app(store_name="incidents_refuse.db")
    client = TestClient(app)
    iid = create_incident(client)
    client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PATIENT, "age_group": "adult"})
    _referral(client, iid)
    refused = client.post(f"/v2/incidents/{iid}/destination", json={"hospital_id": near, "selection": "candidate"})
    assert refused.status_code == 422
