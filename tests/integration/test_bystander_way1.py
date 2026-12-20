"""Scenario a: bystander to Way 1 (ambulance). Real release database; no live OSRM required.

Flow: incident, manual observations, referral with user-selected care requirements, ambulance status, destination,
handover JSON and text, then a correction that must change every view and the revision.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from api.v2.referral_engine import RealReferralService
from tests.integration.support import (
    TS,
    audit_rows,
    create_incident,
    dataset_destination,
    error_code,
    nearest_release_hospital,
)

PATIENT = "P1"
OBS = "O1"
CARE = {"codes": ["emergency_department"], "requirements_source": "user_selected"}


def _obs_path(iid: str, patient: str = PATIENT, obs: str = OBS) -> str:
    return f"/v2/incidents/{iid}/patients/{patient}/observations/{obs}"


def test_bystander_to_way1_end_to_end(make_real_app, release_db, tmp_path):
    app, _clock = make_real_app()
    client = TestClient(app)
    iid = create_incident(client)

    # Patient and manual observations. A second patient keeps one honest unknown.
    assert client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PATIENT, "age_group": "adult"}).status_code == 201
    observed = client.put(_obs_path(iid), json={"code": "breathing_difficulty", "value": True, "status": "confirmed",
                                                "source": "manual", "observed_at": TS, "expected_revision": 0})
    assert observed.status_code == 200, observed.text
    assert observed.json()["patients"][0]["observations"][0]["revision"] == 1
    assert client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": "P2", "age_group": "unknown"}).status_code == 201
    unknown = client.put(_obs_path(iid, "P2"), json={"code": "breathing_difficulty", "value": None, "status": "unknown",
                                                     "source": "manual", "observed_at": TS, "expected_revision": 0})
    assert unknown.status_code == 200, unknown.text
    revision_before_referral = unknown.json()["revision"]

    # Referral with the caller's explicit care requirements. The real engine must receive them.
    referral = client.post(f"/v2/incidents/{iid}/patients/{PATIENT}/referral", json={"care_requirements": CARE})
    assert referral.status_code == 200, referral.text
    view = referral.json()
    snapshot = view["candidates"]["items"][0]
    result = snapshot["result"]
    assert view["candidates"]["state"] == "available"  # Way 1 candidates come from the referral service
    assert result["care_requirements"] == CARE
    assert result["destination_authorized"] is False
    assert result["clinical_rules"] == "not_approved"  # default gate: decision support, no primary designated
    assert result["primary"] is None
    assert snapshot["incident_revision"] == revision_before_referral

    # Destination: a current candidate when the release gives one, else a recorded professional instruction.
    candidates = result.get("candidates") or []
    if candidates:
        chosen = client.post(f"/v2/incidents/{iid}/destination",
                             json={"hospital_id": candidates[0]["hospital_id"], "selection": "candidate"})
        assert chosen.status_code == 200, chosen.text
        assert chosen.json()["destination"]["selection"] == "candidate"
    else:
        hospital = nearest_release_hospital(release_db)
        chosen = dataset_destination(client, iid, hospital["hospital_id"])
        assert chosen["destination"]["selection"] == "instructed_override"
        assert chosen["instructions"][-1]["source"] == "user_reported"
    destination_id = chosen["destination"]["hospital_id"]

    # Ambulance status, labelled as the user reported it (never ems_confirmed without who and when).
    ems = client.post(f"/v2/incidents/{iid}/ems-status", json={"status": "on_the_way", "source": "user_reported"})
    assert ems.status_code == 200, ems.text
    assert ems.json()["transport"]["path"] == "ambulance"
    assert ems.json()["transport"]["ems_status"]["source"] == "user_reported"
    assert ems.json()["transport"]["ems_status"]["confirmed_by"] is None

    # Way 2 stays closed while the ambulance path is in use.
    blocked = client.post(f"/v2/incidents/{iid}/navigation/start", json={"fix": {
        "lat": 13.0827, "lon": 80.2707, "accuracy_m": 10, "captured_at": TS, "source": "gps"}})
    assert blocked.status_code == 409 and error_code(blocked) == "PRECONDITION_FAILED"
    assert "ambulance_path_in_use" in blocked.json()["error"]["details"]["reasons"]

    # Handover: one digest and one revision across the three views.
    before = client.get(f"/v2/incidents/{iid}/handover")
    assert before.status_code == 200, before.text
    summary = before.json()
    assert summary["destination_authorized"] is False
    assert summary["facts"]["destination"]["hospital_id"] == destination_id
    assert {v["summary_digest"] for v in summary["views"].values()} == {summary["summary_digest"]}
    assert {v["incident_revision"] for v in summary["views"].values()} == {summary["incident_revision"]}
    assert "UNKNOWN (not answered; not treated as absent)" in summary["text"]
    assert f"Destination: {summary['facts']['destination']['name']}" in summary["text"]

    # Correction: a new revision that changes every view.
    corrected = client.post(f"/v2/incidents/{iid}/patients/{PATIENT}/observations/{OBS}/correct", json={
        "code": "breathing_difficulty", "value": False, "status": "confirmed", "source": "manual",
        "observed_at": TS, "expected_revision": 1, "reason": "clinician corrected the entry"})
    assert corrected.status_code == 200, corrected.text
    new_revision = corrected.json()["revision"]
    assert new_revision > summary["incident_revision"]

    after = client.get(f"/v2/incidents/{iid}/handover").json()
    assert after["summary_digest"] != summary["summary_digest"]
    assert {v["summary_digest"] for v in after["views"].values()} == {after["summary_digest"]}
    assert {v["incident_revision"] for v in after["views"].values()} == {new_revision}
    clinician = after["views"]["receiving_clinician"]["patients"][0]["observations"][0]
    assert clinician["value"] is False and clinician["revision"] == 2
    assert "breathing_difficulty: False [CONFIRMED] rev 2" in after["text"]

    # A stale correction is refused, and the audit keeps every step.
    stale = client.post(f"/v2/incidents/{iid}/patients/{PATIENT}/observations/{OBS}/correct", json={
        "code": "breathing_difficulty", "value": True, "status": "confirmed", "source": "manual",
        "observed_at": TS, "expected_revision": 1, "reason": "late"})
    assert stale.status_code == 409 and error_code(stale) == "STALE_REVISION"

    kinds = [row[2] for row in audit_rows(tmp_path / "incidents.db", iid)]
    for kind in ("created", "observation_recorded", "referral_recorded", "destination_set",
                 "ems_status_recorded", "observation_corrected"):
        assert kind in kinds, kinds


def test_way1_candidates_use_the_referral_service_seam(make_real_app):
    app, _clock = make_real_app()
    client = TestClient(app)
    services = app.state.v2_services
    assert isinstance(services.referral, RealReferralService), "referral service is not wired in real mode"

    calls: list[dict] = []
    original = services.referral.evaluate

    async def spy(request):
        calls.append(dict(request))
        return await original(request)

    services.referral.evaluate = spy  # records the call; the real engine still answers
    iid = create_incident(client)
    client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PATIENT, "age_group": "adult"})
    response = client.post(f"/v2/incidents/{iid}/patients/{PATIENT}/referral", json={"care_requirements": CARE})
    assert response.status_code == 200, response.text
    assert len(calls) == 1
    assert calls[0]["care_requirements"] == CARE
    assert calls[0]["incident_id"] == iid
    assert response.json()["candidates"]["state"] == "available"


def test_referral_without_care_requirements_is_insufficient_not_guessed(make_real_app):
    app, _clock = make_real_app()
    client = TestClient(app)
    iid = create_incident(client)
    client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PATIENT, "age_group": "adult"})
    client.put(_obs_path(iid), json={"code": "breathing_difficulty", "value": True, "status": "confirmed",
                                     "source": "manual", "observed_at": TS, "expected_revision": 0})
    response = client.post(f"/v2/incidents/{iid}/patients/{PATIENT}/referral")
    assert response.status_code == 200, response.text
    result = response.json()["candidates"]["items"][0]["result"]
    assert result["status"] == "insufficient_information"
    assert result["care_requirements"] is None
    assert result["candidates"] == [] and result["primary"] is None
