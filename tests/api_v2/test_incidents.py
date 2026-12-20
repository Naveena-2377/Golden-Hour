"""Incident workflow tests (WS4): Way 1, Way 2, handover, close. Deterministic: a fake road router and a fake
referral seam, a tmp_path SQLite database and an injected clock. No network, no mock success in real mode."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.v2 import install
from api.v2.config import REPO_ROOT, V2Settings, load_settings
from api.v2.incidents import IncidentService, IncidentStore
from core_v2.errors import RoutingUnavailable

DATASET = "statewide-001"
RULES = "2.0-draft-001"
T0 = datetime(2026, 12, 20, 10, 0, 0, tzinfo=UTC)
TS = "2026-12-20T10:00:00Z"
PAIR = "P1"
OBS = "O1"
ORIGIN_FIX = {"lat": 13.08, "lon": 80.27, "accuracy_m": 10.0, "captured_at": TS, "source": "gps"}


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


class Clock:
    def __init__(self, now: datetime = T0) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class FakeRouting:
    """Deterministic road router. Same interface as OsrmRoutingClient.route()."""

    def __init__(self) -> None:
        self.down = False
        self.calls: list[tuple[str, str]] = []
        self.stamp = TS

    def route(self, origin, destination):
        self.calls.append((f"{origin['lat']},{origin['lon']}", destination["hospital_id"]))
        if self.down:
            raise RoutingUnavailable("OSRM is not reachable")
        dest = destination["coordinates"]
        return {
            "estimate": {
                "duration_s": 600, "distance_m": 8000, "calculated_at": self.stamp,
                "estimated_arrival_at": self.stamp, "engine": "osrm", "traffic_aware": False,
            },
            "coordinates": [[origin["lon"], origin["lat"]], [dest["lon"], dest["lat"]]],
        }


def _candidate(hospital_id: str, name: str) -> dict:
    return {
        "hospital_id": hospital_id,
        "hospital_name": {"en": name},
        "coordinates": {"lat": 13.0, "lon": 80.2},
        "route": {"duration_s": 600, "distance_m": 8000, "calculated_at": TS,
                  "estimated_arrival_at": TS, "engine": "osrm", "traffic_aware": False},
        "matched_capabilities": [], "missing_capabilities": [], "unknown_capabilities": [],
        "availability_status": "unknown", "evidence_ids": [], "reason_codes": [], "warnings": [],
    }


class FakeReferral:
    """Stands in for the WS2 referral seam. Returns a fixed candidate list for the request."""

    async def evaluate(self, request):
        return {
            "incident_id": request["incident_id"],
            "incident_revision": request["incident_revision"],
            "patient_id": request["patient"]["patient_id"],
            "status": "candidates_found",
            "primary": _candidate("SYN-H-A", "Synthetic A"),
            "backups": [_candidate("SYN-H-B", "Synthetic B")],
            "destination_authorized": False,
            "generated_at": TS,
            "dataset_version": DATASET,
            "rules_version": RULES,
            "demo": True,
        }


def make_app(tmp_path, *, clock: Clock | None = None, routing: FakeRouting | None = None,
             referral: bool = True, is_mock: bool = True):
    app = FastAPI()
    install(app, V2Settings(service_mode="mock", demo_mode=True, dataset_version=DATASET,
                            incident_db_path=str(tmp_path / "incidents.db")))
    services = app.state.v2_services
    services.routing = routing or FakeRouting()
    services.referral = FakeReferral() if referral else None
    counter = iter(range(1, 10_000))
    app.state.v2_incidents = IncidentService(
        IncidentStore(tmp_path / "incidents.db"),
        services=services,
        dataset_version=DATASET,
        is_mock=is_mock,
        clock=clock or Clock(),
        new_id=lambda: _uuid(next(counter)),
    )
    return app


def _uuid(n: int) -> str:
    return f"00000000-0000-4000-8000-{n:012d}"


def create(client: TestClient) -> str:
    body = {"dataset_version": DATASET, "rules_version": RULES, "contact_status": "with_patient",
            "language": "en", "reporter_contact": "+91 90000 00000",
            "original_location": {"source": "gps", "lat": 13.08, "lon": 80.27, "accuracy_m": 10.0,
                                  "captured_at": TS}}
    response = client.post("/v2/incidents", json=body)
    assert response.status_code == 201, response.text
    return response.json()["incident_id"]


def observation(value=True, status="confirmed", expected=0, reason=None) -> dict:
    body = {"code": "breathing_difficulty", "value": value, "status": status, "source": "manual",
            "observed_at": TS, "expected_revision": expected}
    if reason is not None:
        body["reason"] = reason
    return body


def fix(captured: str = TS, accuracy: float | None = 10.0, lat: float = 13.08, lon: float = 80.27) -> dict:
    return {"lat": lat, "lon": lon, "accuracy_m": accuracy, "captured_at": captured, "source": "gps"}


def base(client: TestClient, iid: str) -> None:
    """One patient with one observation, referral run, primary candidate picked."""
    assert client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PAIR, "age_group": "adult"}).status_code == 201
    assert client.put(f"/v2/incidents/{iid}/patients/{PAIR}/observations/{OBS}", json=observation()).status_code == 200
    assert client.post(f"/v2/incidents/{iid}/patients/{PAIR}/referral").status_code == 200
    response = client.post(f"/v2/incidents/{iid}/destination",
                           json={"hospital_id": "SYN-H-A", "selection": "candidate"})
    assert response.status_code == 200, response.text


def advise(client: TestClient, iid: str) -> None:
    response = client.post(f"/v2/incidents/{iid}/ems-status",
                           json={"transport_advice": {"advised_by": "EMS desk", "advised_at": TS}})
    assert response.status_code == 200, response.text


def error_code(response) -> str:
    return response.json()["error"]["code"]


# ---- configuration ----------------------------------------------------------------------------
def test_incident_db_path_default_and_override_are_local_and_absolute():
    default = load_settings({"SERVICE_MODE": "mock"})
    assert default.incident_db_path == str(REPO_ROOT / "data" / "out" / "incidents.db")
    custom = load_settings({"SERVICE_MODE": "mock", "INCIDENT_DB_PATH": "/tmp/x/inc.db"})
    assert custom.incident_db_path.endswith("inc.db")


# ---- Way 2 precondition -----------------------------------------------------------------------
def test_navigation_start_without_advice_or_destination_is_409_with_reasons(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    response = client.post(f"/v2/incidents/{iid}/navigation/start", json={"fix": fix()})
    assert response.status_code == 409
    assert error_code(response) == "PRECONDITION_FAILED"
    reasons = response.json()["error"]["details"]["reasons"]
    assert "ems_advice_not_recorded" in reasons
    assert "destination_not_confirmed" in reasons


def test_navigation_start_with_advice_but_no_destination_is_409(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    advise(client, iid)
    response = client.post(f"/v2/incidents/{iid}/navigation/start", json={"fix": fix()})
    assert response.status_code == 409
    assert response.json()["error"]["details"]["reasons"] == ["destination_not_confirmed"]


def test_navigation_start_with_advice_and_destination_is_allowed(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    base(client, iid)
    advise(client, iid)
    response = client.post(f"/v2/incidents/{iid}/navigation/start", json={"fix": fix()})
    assert response.status_code == 200, response.text
    nav = response.json()["navigation"]
    assert nav["state"] == "active" and nav["route_state"] == "fresh"
    assert nav["eta"]["state"] == "available" and nav["eta"]["duration_s"] == 600


def test_navigation_start_refused_when_ambulance_path_in_use(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    base(client, iid)
    advise(client, iid)
    client.post(f"/v2/incidents/{iid}/ems-status", json={"status": "on_the_way"})
    response = client.post(f"/v2/incidents/{iid}/navigation/start", json={"fix": fix()})
    assert response.status_code == 409
    assert "ambulance_path_in_use" in response.json()["error"]["details"]["reasons"]


# ---- routing down: cached route, ETA unavailable, never straight-line -------------------------
def test_eta_unavailable_with_cached_route_when_routing_goes_down(tmp_path):
    clock, routing = Clock(), FakeRouting()
    client = TestClient(make_app(tmp_path, clock=clock, routing=routing))
    iid = create(client)
    base(client, iid)
    advise(client, iid)
    started = client.post(f"/v2/incidents/{iid}/navigation/start", json={"fix": fix()}).json()["navigation"]
    cached_timestamp = started["route"]["route_timestamp"]

    routing.down = True
    routing.stamp = iso(T0 + timedelta(seconds=40))
    clock.now = T0 + timedelta(seconds=40)
    later = iso(T0 + timedelta(seconds=40))
    response = client.post(f"/v2/incidents/{iid}/navigation/update", json={"fix": fix(captured=later)})
    assert response.status_code == 200, response.text
    nav = response.json()["navigation"]
    assert nav["route_state"] == "cached"
    assert nav["route"]["route_timestamp"] == cached_timestamp
    assert nav["eta"]["state"] == "unavailable"
    assert nav["eta"]["duration_s"] is None and nav["eta"]["eta_at"] is None
    assert "routing_unavailable" in [w["code"] for w in nav["warnings"]]


def test_start_while_routing_down_has_no_route_and_no_eta(tmp_path):
    routing = FakeRouting()
    routing.down = True
    client = TestClient(make_app(tmp_path, routing=routing))
    iid = create(client)
    base(client, iid)
    advise(client, iid)
    nav = client.post(f"/v2/incidents/{iid}/navigation/start", json={"fix": fix()}).json()["navigation"]
    assert nav["route"] is None and nav["route_state"] == "none"
    assert nav["eta"]["state"] == "unavailable"


# ---- deviation, warnings, arrival --------------------------------------------------------------
def test_deviation_reroutes_to_same_destination_only_after_debounce(tmp_path):
    clock, routing = Clock(), FakeRouting()
    client = TestClient(make_app(tmp_path, clock=clock, routing=routing))
    iid = create(client)
    base(client, iid)
    advise(client, iid)
    client.post(f"/v2/incidents/{iid}/navigation/start", json={"fix": fix()})
    calls_after_start = len(routing.calls)

    off = fix(captured=iso(T0 + timedelta(seconds=1)), lon=80.40)
    clock.now = T0 + timedelta(seconds=1)
    first = client.post(f"/v2/incidents/{iid}/navigation/update", json={"fix": off}).json()["navigation"]
    assert first["off_route"] is True and first["reroute_count"] == 0
    assert len(routing.calls) == calls_after_start  # not yet: debounce

    off2 = fix(captured=iso(T0 + timedelta(seconds=12)), lon=80.40)
    clock.now = T0 + timedelta(seconds=12)
    second = client.post(f"/v2/incidents/{iid}/navigation/update", json={"fix": off2}).json()["navigation"]
    assert second["reroute_count"] == 1
    assert routing.calls[-1][1] == "SYN-H-A"  # same destination


def test_changing_hospital_during_navigation_needs_renewed_ems_confirmation(tmp_path):
    clock = Clock()
    client = TestClient(make_app(tmp_path, clock=clock))
    iid = create(client)
    base(client, iid)
    advise(client, iid)
    client.post(f"/v2/incidents/{iid}/navigation/start", json={"fix": fix()})
    instruction = {"given_by": "Dr Asha", "role": "professional", "source": "user_reported", "given_at": TS}
    response = client.post(f"/v2/incidents/{iid}/destination",
                           json={"hospital_id": "SYN-H-B", "selection": "instructed_override",
                                 "instruction": instruction})
    assert response.status_code == 409
    assert "renewed_ems_confirmation_required" in response.json()["error"]["details"]["reasons"]


def test_warnings_for_stale_gps_low_accuracy_permission_and_network(tmp_path):
    clock = Clock()
    client = TestClient(make_app(tmp_path, clock=clock))
    iid = create(client)
    base(client, iid)
    advise(client, iid)
    client.post(f"/v2/incidents/{iid}/navigation/start", json={"fix": fix(accuracy=80.0)})
    nav = client.get(f"/v2/incidents/{iid}").json()["navigation"]
    assert "low_accuracy" in [w["code"] for w in nav["warnings"]]

    stale = iso(T0 - timedelta(seconds=20))
    update = client.post(f"/v2/incidents/{iid}/navigation/update",
                         json={"fix": fix(captured=stale), "permission": "lost", "network": "offline"})
    codes = [w["code"] for w in update.json()["navigation"]["warnings"]]
    assert "stale_gps" in codes and "permission_lost" in codes and "network_lost" in codes
    for warning in update.json()["navigation"]["warnings"]:
        assert warning["still_works"]


def test_arrival_stops_tracking_and_records_time(tmp_path):
    clock = Clock()
    client = TestClient(make_app(tmp_path, clock=clock))
    iid = create(client)
    base(client, iid)
    advise(client, iid)
    client.post(f"/v2/incidents/{iid}/navigation/start", json={"fix": fix()})
    clock.now = T0 + timedelta(minutes=9)
    arrived = client.post(f"/v2/incidents/{iid}/navigation/arrive", json={})
    assert arrived.status_code == 200, arrived.text
    nav = arrived.json()["navigation"]
    assert nav["state"] == "arrived" and nav["tracking"] is False
    assert nav["arrived_at"] == iso(T0 + timedelta(minutes=9))
    after = client.post(f"/v2/incidents/{iid}/navigation/update", json={"fix": fix()})
    assert after.status_code == 409
    assert "navigation_not_active" in after.json()["error"]["details"]["reasons"]


# ---- Way 1: EMS status labels -----------------------------------------------------------------
def test_ems_status_is_user_reported_unless_ems_confirmed_with_who_and_when(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    reported = client.post(f"/v2/incidents/{iid}/ems-status", json={"status": "requested"})
    assert reported.json()["transport"]["ems_status"]["source"] == "user_reported"
    assert reported.json()["transport"]["ems_status"]["confirmed_by"] is None

    no_who = client.post(f"/v2/incidents/{iid}/ems-status",
                         json={"status": "on_the_way", "source": "ems_confirmed"})
    assert no_who.status_code == 422

    claimed = client.post(f"/v2/incidents/{iid}/ems-status",
                          json={"status": "on_the_way", "source": "user_reported",
                                "confirmed_by": "Driver", "confirmed_at": TS})
    assert claimed.status_code == 422

    confirmed = client.post(f"/v2/incidents/{iid}/ems-status",
                            json={"status": "arrived", "source": "ems_confirmed",
                                  "confirmed_by": "EMS control 7", "confirmed_at": TS})
    ems = confirmed.json()["transport"]["ems_status"]
    assert ems["source"] == "ems_confirmed" and ems["confirmed_by"] == "EMS control 7"
    assert ems["confirmed_at"] == TS


# ---- destination override ---------------------------------------------------------------------
def test_destination_changes_need_a_recorded_instruction(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    base(client, iid)  # SYN-H-A confirmed by a candidate pick

    no_instruction = client.post(f"/v2/incidents/{iid}/destination",
                                 json={"hospital_id": "SYN-H-B", "selection": "candidate"})
    assert no_instruction.status_code == 409
    assert "override_requires_instruction" in no_instruction.json()["error"]["details"]["reasons"]

    missing = client.post(f"/v2/incidents/{iid}/destination",
                          json={"hospital_id": "SYN-H-B", "selection": "instructed_override"})
    assert missing.status_code == 422

    instruction = {"given_by": "EMS control 7", "role": "ems", "source": "ems_confirmed", "given_at": TS}
    done = client.post(f"/v2/incidents/{iid}/destination",
                       json={"hospital_id": "SYN-H-B", "selection": "instructed_override",
                             "instruction": instruction})
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["destination"]["hospital_id"] == "SYN-H-B"
    record = body["instructions"][-1]
    assert record["given_by"] == "EMS control 7" and record["given_at"] == TS and record["role"] == "ems"


def test_candidate_must_come_from_the_referral_result(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    assert client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PAIR, "age_group": "adult"}).status_code == 201
    response = client.post(f"/v2/incidents/{iid}/destination",
                           json={"hospital_id": "SYN-H-C", "selection": "candidate"})
    assert response.status_code == 422


# ---- observations: revisions and stale rejection ----------------------------------------------
def test_stale_observation_revision_is_rejected_and_corrections_are_new_revisions(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PAIR, "age_group": "adult"})
    path = f"/v2/incidents/{iid}/patients/{PAIR}/observations/{OBS}"
    assert client.put(path, json=observation(expected=0)).json()["patients"][0]["observations"][0]["revision"] == 1

    stale = client.put(path, json=observation(expected=0, value=False))
    assert stale.status_code == 409 and error_code(stale) == "STALE_REVISION"
    assert stale.json()["error"]["details"]["current_revision"] == 1

    fixed = client.post(f"{path}/correct", json=observation(expected=1, value=False, reason="clinician correction"))
    assert fixed.status_code == 200
    assert fixed.json()["patients"][0]["observations"][0]["revision"] == 2

    again = client.post(f"{path}/correct", json=observation(expected=1, value=True, reason="late"))
    assert again.status_code == 409 and error_code(again) == "STALE_REVISION"


def test_unknown_is_stored_as_unknown_and_needs_no_value(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PAIR, "age_group": "unknown"})
    path = f"/v2/incidents/{iid}/patients/{PAIR}/observations/{OBS}"
    ok = client.put(path, json=observation(value=None, status="unknown"))
    assert ok.status_code == 200
    assert ok.json()["patients"][0]["observations"][0]["status"] == "unknown"
    bad = client.put(f"{path}x", json=observation(value=True, status="unknown"))
    assert bad.status_code == 422


# ---- handover -----------------------------------------------------------------------------------
def test_handover_views_match_and_follow_a_correction(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    base(client, iid)
    before = client.get(f"/v2/incidents/{iid}/handover")
    assert before.status_code == 200, before.text
    summary = before.json()
    digests = {v["summary_digest"] for v in summary["views"].values()}
    assert digests == {summary["summary_digest"]}
    assert summary["destination_authorized"] is False
    assert summary["facts"]["destination"]["instruction"] is None
    assert summary["facts"]["destination"]["hospital_id"] == "SYN-H-A"
    assert summary["views"]["driver"]["call_back"]["state"] == "recorded"

    path = f"/v2/incidents/{iid}/patients/{PAIR}/observations/{OBS}"
    client.post(f"{path}/correct", json=observation(expected=1, value=False, reason="corrected by clinician"))
    after = client.get(f"/v2/incidents/{iid}/handover").json()
    assert after["summary_digest"] != summary["summary_digest"]
    assert {v["summary_digest"] for v in after["views"].values()} == {after["summary_digest"]}
    assert {v["incident_revision"] for v in after["views"].values()} == {after["incident_revision"]}
    clinician_obs = after["views"]["receiving_clinician"]["patients"][0]["observations"][0]
    assert clinician_obs["value"] is False and clinician_obs["revision"] == 2
    assert "breathing_difficulty: False [CONFIRMED] rev 2" in after["text"]
    assert f"Destination: {after['facts']['destination']['name']}" in after["text"]


def test_handover_shows_unknown_and_uncertainties_without_generated_text(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PAIR, "age_group": "adult"})
    client.put(f"/v2/incidents/{iid}/patients/{PAIR}/observations/{OBS}",
               json=observation(value=None, status="unknown"))
    summary = client.get(f"/v2/incidents/{iid}/handover").json()
    assert any("unknown observation" in item for item in summary["facts"]["uncertainties"])
    assert "UNKNOWN (not answered; not treated as absent)" in summary["text"]
    assert "No destination confirmed." in summary["facts"]["uncertainties"]


# ---- close keeps the record ---------------------------------------------------------------------
def test_close_requires_reason_and_keeps_the_record(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    base(client, iid)
    assert client.post(f"/v2/incidents/{iid}/close", json={}).status_code == 422

    closed = client.post(f"/v2/incidents/{iid}/close", json={"reason": "handed over to ambulance team"})
    assert closed.status_code == 200
    assert closed.json()["status"] == "closed"
    assert closed.json()["closed"]["reason"] == "handed over to ambulance team"

    again = client.get(f"/v2/incidents/{iid}")
    assert again.json()["patients"][0]["observations"][0]["value"] is True

    write = client.put(f"/v2/incidents/{iid}/patients/{PAIR}/observations/O2", json=observation(expected=0))
    assert write.status_code == 409
    assert write.json()["error"]["details"]["reasons"] == ["incident_closed"]
    assert client.post(f"/v2/incidents/{iid}/close", json={"reason": "again"}).status_code == 409

    store_path = tmp_path / "incidents.db"
    conn = sqlite3.connect(store_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM incidents WHERE incident_id = ?", (iid,)).fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM observations WHERE incident_id = ?", (iid,)).fetchone()[0] == 1
        kinds = [r[0] for r in conn.execute("SELECT kind FROM audit_events WHERE incident_id = ? ORDER BY seq", (iid,))]
        assert "closed" in kinds and kinds[0] == "created"
    finally:
        conn.close()


# ---- unavailable integrations are explicit ------------------------------------------------------
def test_referral_not_configured_is_explicit_503(tmp_path):
    client = TestClient(make_app(tmp_path, referral=False))
    iid = create(client)
    client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PAIR, "age_group": "adult"})
    response = client.post(f"/v2/incidents/{iid}/patients/{PAIR}/referral")
    assert response.status_code == 503
    assert response.json()["error"]["details"]["state"] == "not_configured"
    assert client.get(f"/v2/incidents/{iid}").json()["candidates"]["state"] == "unavailable"


def test_pre_arrival_is_mock_only_and_labelled(tmp_path):
    mock_client = TestClient(make_app(tmp_path / "m"))
    iid = create(mock_client)
    mock = mock_client.post(f"/v2/incidents/{iid}/pre-arrival-notification")
    assert mock.status_code == 200 and mock.json()["label"] == "MOCK"

    real_client = TestClient(make_app(tmp_path / "r", is_mock=False))
    iid2 = create(real_client)
    real = real_client.post(f"/v2/incidents/{iid2}/pre-arrival-notification")
    assert real.status_code == 503
    assert real.json()["error"]["details"]["state"] == "not_configured"


def test_unknown_incident_is_404(tmp_path):
    client = TestClient(make_app(tmp_path))
    response = client.get("/v2/incidents/00000000-0000-4000-8000-000000000999")
    assert response.status_code == 404
    assert error_code(response) == "INCIDENT_NOT_FOUND"


def test_patient_limit_is_twenty(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    for n in range(20):
        assert client.post(f"/v2/incidents/{iid}/patients",
                           json={"patient_id": f"P{n}", "age_group": "unknown"}).status_code == 201
    assert client.post(f"/v2/incidents/{iid}/patients",
                       json={"patient_id": "P20", "age_group": "unknown"}).status_code == 422


@pytest.mark.parametrize("path", ["/v2/incidents/not-a-uuid", "/v2/incidents/not-a-uuid/handover"])
def test_bad_incident_id_is_rejected_by_the_envelope(tmp_path, path):
    client = TestClient(make_app(tmp_path))
    response = client.get(path)
    assert response.status_code == 422
    assert error_code(response) == "INVALID_REQUEST"


# ---- transport workflows: self-transport, referral care requirements, ranked candidates (WS4) -----------
class RecordingReferral(FakeReferral):
    """Records each request, then answers like FakeReferral. Used to prove the seam receives care requirements."""

    def __init__(self, *, ranked_only: bool = False) -> None:
        self.requests: list[dict] = []
        self.ranked_only = ranked_only

    async def evaluate(self, request):
        self.requests.append(request)
        result = await super().evaluate(request)
        if self.ranked_only:  # not-approved mode: decision-support list, no primary designated
            result["primary"], result["backups"] = None, []
            result["clinical_rules"] = "not_approved"
            result["candidates"] = [_candidate("SYN-H-A", "Synthetic A"), _candidate("SYN-H-B", "Synthetic B")]
        return result


def _self_start(client: TestClient, iid: str, hospital_id: str, selection: str, captured: str = TS):
    return client.post(f"/v2/incidents/{iid}/navigation/self-transport/start",
                       json={"fix": fix(captured=captured), "hospital_id": hospital_id, "selection": selection})


def test_referral_run_forwards_user_selected_care_requirements_to_the_seam(tmp_path):
    referral = RecordingReferral()
    app = make_app(tmp_path)
    app.state.v2_services.referral = referral
    client = TestClient(app)
    iid = create(client)
    client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PAIR, "age_group": "adult"})
    care = {"codes": ["ct", "icu"], "requirements_source": "user_selected"}
    response = client.post(f"/v2/incidents/{iid}/patients/{PAIR}/referral", json={"care_requirements": care})
    assert response.status_code == 200, response.text
    assert referral.requests[-1]["care_requirements"] == care
    assert response.json()["candidates"]["state"] == "available"


def test_referral_run_without_body_sends_no_requirements(tmp_path):
    referral = RecordingReferral()
    app = make_app(tmp_path)
    app.state.v2_services.referral = referral
    client = TestClient(app)
    iid = create(client)
    client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PAIR, "age_group": "adult"})
    assert client.post(f"/v2/incidents/{iid}/patients/{PAIR}/referral").status_code == 200
    assert referral.requests[-1]["care_requirements"] is None


def test_requirements_must_name_the_source_as_user_selected(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PAIR, "age_group": "adult"})
    bad = client.post(f"/v2/incidents/{iid}/patients/{PAIR}/referral",
                      json={"care_requirements": {"codes": ["ct"], "requirements_source": "inferred"}})
    assert bad.status_code == 422


def test_ranked_candidate_from_not_approved_referral_can_be_chosen(tmp_path):
    app = make_app(tmp_path)
    app.state.v2_services.referral = RecordingReferral(ranked_only=True)
    client = TestClient(app)
    iid = create(client)
    client.post(f"/v2/incidents/{iid}/patients", json={"patient_id": PAIR, "age_group": "adult"})
    client.post(f"/v2/incidents/{iid}/patients/{PAIR}/referral")
    chosen = client.post(f"/v2/incidents/{iid}/destination", json={"hospital_id": "SYN-H-B", "selection": "candidate"})
    assert chosen.status_code == 200, chosen.text
    assert chosen.json()["destination"]["rank"] == "ranked"


def test_self_transport_needs_no_ems_advice_and_is_user_directed(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    response = _self_start(client, iid, "SYN-H-A", "dataset_hospital")
    assert response.status_code == 200, response.text
    view = response.json()
    nav = view["navigation"]
    assert view["transport"]["path"] == "self_transport"
    assert view["transport"]["transport_advice"] is None
    assert nav["transport_mode"] == "self_transport"
    assert nav["source"] == "user_directed" and nav["source"] != "ems_confirmed"
    assert nav["destination_authorized"] is False
    assert "not_ems_authorised" in [w["code"] for w in nav["warnings"]]
    assert view["instructions"][-1]["source"] == "user_directed"


def test_self_transport_candidate_must_be_in_the_current_referral(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    base(client, iid)  # referral result holds SYN-H-A (primary) and SYN-H-B (backup)
    not_listed = _self_start(client, iid, "SYN-H-C", "candidate")
    assert not_listed.status_code == 422
    assert client.get(f"/v2/incidents/{iid}").json()["navigation"] is None
    assert _self_start(client, iid, "SYN-H-B", "candidate").status_code == 200


def test_self_transport_blocks_destination_change_and_ambulance_path(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    assert _self_start(client, iid, "SYN-H-A", "dataset_hospital").status_code == 200
    instruction = {"given_by": "EMS control 7", "role": "ems", "source": "ems_confirmed", "given_at": TS}
    change = client.post(f"/v2/incidents/{iid}/destination",
                         json={"hospital_id": "SYN-H-B", "selection": "instructed_override", "instruction": instruction})
    assert change.status_code == 409
    assert "self_transport_destination_fixed" in change.json()["error"]["details"]["reasons"]
    ems = client.post(f"/v2/incidents/{iid}/ems-status", json={"status": "on_the_way", "source": "user_reported"})
    assert ems.status_code == 409
    assert "self_transport_in_progress" in ems.json()["error"]["details"]["reasons"]


def test_self_transport_cannot_restart_after_arrival(tmp_path):
    clock = Clock()
    client = TestClient(make_app(tmp_path, clock=clock))
    iid = create(client)
    assert _self_start(client, iid, "SYN-H-A", "dataset_hospital").status_code == 200
    clock.now = T0 + timedelta(minutes=5)
    assert client.post(f"/v2/incidents/{iid}/navigation/arrive", json={}).status_code == 200
    again = _self_start(client, iid, "SYN-H-A", "dataset_hospital")
    assert again.status_code == 409
    assert "navigation_already_finished" in again.json()["error"]["details"]["reasons"]


def test_self_transport_unknown_release_hospital_is_refused(tmp_path):
    client = TestClient(make_app(tmp_path))
    iid = create(client)
    response = _self_start(client, iid, "NO-SUCH-HOSPITAL", "dataset_hospital")
    assert response.status_code == 404
    assert error_code(response) == "HOSPITAL_NOT_FOUND"


def test_self_transport_routing_down_gives_no_route_and_no_eta(tmp_path):
    routing = FakeRouting()
    routing.down = True
    client = TestClient(make_app(tmp_path, routing=routing))
    iid = create(client)
    nav = _self_start(client, iid, "SYN-H-A", "dataset_hospital").json()["navigation"]
    assert nav["route"] is None and nav["route_state"] == "none"
    assert nav["eta"]["state"] == "unavailable" and nav["eta"]["duration_s"] is None
