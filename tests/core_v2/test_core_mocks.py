"""Tests for core_v2 interfaces and mocks. Owner: M1.

Run:  PYTHONPATH=. pytest tests/core_v2 -q
Every mock output is validated against contracts/v2. Voice tests drive the real protocol rules.
"""
from __future__ import annotations

import asyncio
import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from core_v2.errors import (
    DatasetVersionMismatch,
    HospitalNotFound,
    InvalidRequest,
    RoutingUnavailable,
    RulesVersionMismatch,
    VoiceProtocolError,
)
from core_v2.interfaces import (
    AssessmentService,
    GuidanceService,
    HospitalRepository,
    NavigationService,
    ReferralService,
    VoiceService,
)
from core_v2.mocks import (
    MockAssessmentService,
    MockGuidanceService,
    MockHospitalRepository,
    MockNavigationService,
    MockReferralService,
    MockRoutingClient,
    MockVoiceService,
)
from core_v2.mocks.services import FIXED_NOW, MOCK_DATASET_VERSION, MOCK_RULES_VERSION

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "contracts" / "v2"
FIXTURES = CONTRACT / "fixtures"
INCIDENT = "3f2a9c1e-7b4d-4e8a-9c2f-1a5b6c7d8e90"

DOMAIN = json.loads((CONTRACT / "domain.schema.json").read_text(encoding="utf-8"))
VOICE = json.loads((CONTRACT / "voice.schema.json").read_text(encoding="utf-8"))
REG = (Registry()
       .with_resource("domain.schema.json", Resource.from_contents(DOMAIN, default_specification=DRAFT202012))
       .with_resource("voice.schema.json", Resource.from_contents(VOICE, default_specification=DRAFT202012)))


def assert_valid(def_name: str, instance) -> None:
    validator = Draft202012Validator({"$ref": f"domain.schema.json#/$defs/{def_name}"}, registry=REG)
    errors = list(validator.iter_errors(instance))
    assert errors == [], [e.message for e in errors[:3]]


def assert_valid_voice(instance) -> None:
    errors = list(Draft202012Validator(VOICE, registry=REG).iter_errors(instance))
    assert errors == [], [e.message for e in errors[:3]]


def origin(lat=13.000, lon=80.200) -> dict:
    return {"lat": lat, "lon": lon, "accuracy_m": 12.5, "heading_deg": None, "captured_at": FIXED_NOW, "source": "gps"}


def patient(observations=None) -> dict:
    return {"patient_id": "P1", "age_group": "adult", "observations": observations or []}


def breathing(value: bool, status: str = "reported") -> dict:
    return {"observation_id": "O-1", "code": "breathing_difficulty", "value": value, "status": status,
            "source": "voice", "observed_at": FIXED_NOW}


def referral_request(observations=None, **overrides) -> dict:
    base = {
        "incident_id": INCIDENT, "incident_revision": 3,
        "patient": patient([breathing(True)] if observations is None else observations),
        "origin": origin(), "dataset_version": MOCK_DATASET_VERSION, "rules_version": MOCK_RULES_VERSION,
    }
    base.update(overrides)
    return base


def build_services(routing: MockRoutingClient | None = None, clock=lambda: FIXED_NOW):
    repo = MockHospitalRepository()
    assessment = MockAssessmentService()
    routing = routing or MockRoutingClient(now=clock())
    referral = MockReferralService(repo, assessment, routing, clock=clock)
    navigation = MockNavigationService(repo, routing, clock=clock)
    return repo, assessment, routing, referral, navigation


# ---- structure ---------------------------------------------------------------

def test_core_runs_without_fastapi():
    code = "import core_v2, core_v2.mocks, core_v2.interfaces, sys; sys.exit(1 if 'fastapi' in sys.modules else 0)"
    env = {**os.environ, "PYTHONPATH": str(ROOT)}
    result = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, check=False)
    assert result.returncode == 0, result.stderr.decode()


def test_mocks_satisfy_their_protocols():
    repo, assessment, _routing, referral, navigation = build_services()
    assert isinstance(repo, HospitalRepository)
    assert isinstance(assessment, AssessmentService)
    assert isinstance(referral, ReferralService)
    assert isinstance(navigation, NavigationService)
    assert isinstance(MockGuidanceService(), GuidanceService)
    assert isinstance(MockVoiceService(), VoiceService)


# ---- repository ----------------------------------------------------------------

def test_repository_returns_synthetic_hospitals_and_manifest():
    repo = MockHospitalRepository()
    for hid in ["SYN-H-A", "SYN-H-B", "SYN-H-H"]:
        record = repo.get(hid)
        assert_valid("hospital", record)
        assert record["name"]["en"].startswith("SYNTHETIC SAMPLE")
    assert_valid("datasetManifest", repo.get_manifest())


def test_repository_errors_are_typed():
    repo = MockHospitalRepository()
    with pytest.raises(HospitalNotFound):
        repo.get("SYN-H-Z")
    with pytest.raises(DatasetVersionMismatch):
        repo.get("SYN-H-B", dataset_version="demo-999")


def test_spatial_search_skips_unknown_coordinates_and_sorts_by_distance():
    repo = MockHospitalRepository()
    found = repo.search({"lat": 13.000, "lon": 80.200}, {})
    ids = [h["hospital_id"] for h in found]
    assert "SYN-H-F" not in ids  # unknown coordinates are never spatially searched
    assert ids == ["SYN-H-A", "SYN-H-B", "SYN-H-C", "SYN-H-D", "SYN-H-E", "SYN-H-G", "SYN-H-H"]


def test_evidence_lookup_omits_unknown_ids():
    repo = MockHospitalRepository()
    found = repo.get_evidence(["EV-SYN-001", "EV-NOPE"])
    assert [e["evidence_id"] for e in found] == ["EV-SYN-001"]


# ---- assessment ----------------------------------------------------------------

def assess(observations) -> dict:
    return MockAssessmentService().evaluate({
        "incident_id": INCIDENT, "incident_revision": 3, "patient": patient(observations),
        "language": "en", "rules_version": MOCK_RULES_VERSION,
    })


def test_assessment_without_answer_asks_the_question():
    result = assess([])
    assert_valid("assessmentResponse", result)
    assert result["care_profile"]["assessment_status"] == "insufficient_information"
    assert result["next_question_id"] == "Q_BREATHING"
    assert result["care_profile"]["rule_status"] == "draft"


def test_unconfirmed_or_unknown_answers_do_not_count_as_answers():
    result = assess([breathing(True, status="unknown")])
    assert result["care_profile"]["assessment_status"] == "insufficient_information"


def test_positive_answer_gives_red_and_requires_ed_with_ct():
    result = assess([breathing(True)])
    assert_valid("assessmentResponse", result)
    assert result["care_profile"]["urgency"] == "red"
    assert result["care_profile"]["required_capabilities"] == ["emergency_department", "ct"]


def test_assessment_rejects_other_rules_version():
    with pytest.raises(RulesVersionMismatch):
        MockAssessmentService().evaluate({"incident_id": INCIDENT, "incident_revision": 1, "patient": patient(),
                                          "language": "en", "rules_version": "9.9"})


# ---- referral --------------------------------------------------------------------

def test_referral_primary_and_backups_follow_the_scenario_rules():
    _, _, _, referral, _ = build_services()
    result = asyncio.run(referral.evaluate(referral_request()))
    assert_valid("referralResult", result)
    assert result["status"] == "candidates_found"
    assert result["destination_authorized"] is False
    assert result["primary"]["hospital_id"] == "SYN-H-B"
    backups = [c["hospital_id"] for c in result["backups"]]
    assert backups == ["SYN-H-C", "SYN-H-G"]  # ranked by route duration; at most two backups
    # Excluded by rule: A (ct absent), D (outage), E (no road route), F (no coordinates), H (conflicting ct)
    returned = {result["primary"]["hospital_id"], *backups}
    assert returned.isdisjoint({"SYN-H-A", "SYN-H-D", "SYN-H-E", "SYN-H-F", "SYN-H-H"})


def test_unconfirmed_readiness_is_kept_but_labelled_unknown():
    _, _, _, referral, _ = build_services()
    result = asyncio.run(referral.evaluate(referral_request()))
    backup_c = next(c for c in result["backups"] if c["hospital_id"] == "SYN-H-C")
    assert backup_c["availability_status"] == "unknown"


def test_outage_expires_with_the_clock():
    """With B, C, E and G unreachable, only D can be primary, and only after its outage ends at 13:00Z."""
    unreachable = frozenset({"SYN-H-B", "SYN-H-C", "SYN-H-E", "SYN-H-G"})
    _, _, _, referral, _ = build_services(routing=MockRoutingClient(unreachable=unreachable),
                                          clock=lambda: "2026-12-19T10:00:00Z")
    during = asyncio.run(referral.evaluate(referral_request()))
    assert during["status"] == "routing_unavailable"  # D still in outage at 10:00Z

    _, _, _, referral, _ = build_services(routing=MockRoutingClient(unreachable=unreachable),
                                          clock=lambda: "2026-12-19T14:00:00Z")
    after = asyncio.run(referral.evaluate(referral_request()))
    assert after["status"] == "candidates_found"
    assert after["primary"]["hospital_id"] == "SYN-H-D"


def test_all_routes_failing_reports_routing_unavailable():
    routing = MockRoutingClient(unreachable=frozenset({"SYN-H-B", "SYN-H-C", "SYN-H-E", "SYN-H-G"}))
    _, _, _, referral, _ = build_services(routing=routing)
    result = asyncio.run(referral.evaluate(referral_request()))
    assert result["status"] == "routing_unavailable"
    assert result["primary"] is None
    assert_valid("referralResult", result)


def test_client_supplied_care_requirements_are_rejected():
    _, _, _, referral, _ = build_services()
    with pytest.raises(InvalidRequest):
        asyncio.run(referral.evaluate(referral_request(required_capabilities=["ct"])))


def test_referral_checks_versions():
    _, _, _, referral, _ = build_services()
    with pytest.raises(DatasetVersionMismatch):
        asyncio.run(referral.evaluate(referral_request(dataset_version="demo-999")))
    with pytest.raises(RulesVersionMismatch):
        asyncio.run(referral.evaluate(referral_request(rules_version="9.9")))


def test_unanswered_question_returns_insufficient_information():
    _, _, _, referral, _ = build_services()
    result = asyncio.run(referral.evaluate(referral_request(observations=[])))
    assert result["status"] == "insufficient_information"
    assert result["primary"] is None and result["backups"] == []


def test_mock_routes_are_labelled_mock_never_osrm():
    _, _, _, referral, _ = build_services()
    result = asyncio.run(referral.evaluate(referral_request()))
    assert result["primary"]["route"]["engine"] == "mock"
    assert any(w.startswith("MOCK") for w in result["primary"]["warnings"])


# ---- navigation and guidance -------------------------------------------------------

def test_navigation_route_uses_lon_lat_order_and_is_labelled():
    _, _, _, _, navigation = build_services()
    route = asyncio.run(navigation.get_route({
        "incident_id": INCIDENT, "origin": origin(), "destination_hospital_id": "SYN-H-B",
        "dataset_version": MOCK_DATASET_VERSION}))
    assert_valid("navigationRoute", route)
    assert route["geometry"]["coordinates"][0] == [80.200, 13.000]
    assert any(w.startswith("MOCK") for w in route["warnings"])


def test_navigation_errors_are_typed():
    _, _, _, _, navigation = build_services()
    with pytest.raises(HospitalNotFound):
        asyncio.run(navigation.get_route({"incident_id": INCIDENT, "origin": origin(),
                                          "destination_hospital_id": "SYN-H-Z", "dataset_version": MOCK_DATASET_VERSION}))
    with pytest.raises(RoutingUnavailable):
        asyncio.run(navigation.get_route({"incident_id": INCIDENT, "origin": origin(),
                                          "destination_hospital_id": "SYN-H-E", "dataset_version": MOCK_DATASET_VERSION}))


def test_guidance_in_demo_is_draft_and_in_non_demo_is_empty():
    request = {"guidance_ids": ["G-1"], "language": "en", "rules_version": MOCK_RULES_VERSION}
    demo = MockGuidanceService(demo=True).retrieve(request)
    assert_valid("guidanceResponse", demo)
    assert demo["items"][0]["review_status"] == "draft"
    live = MockGuidanceService(demo=False).retrieve(request)
    assert live["items"] == []
    assert live["warnings"]


# ---- voice -----------------------------------------------------------------------

SESSION_CONTEXT = {"language": "tanglish", "incident_id": INCIDENT}
INCIDENT_FIXTURE = json.loads((FIXTURES / "incident.synthetic.json").read_text(encoding="utf-8"))


def _context_event(session, sequence: int) -> dict:
    return {"protocol_version": "2.0", "type": "context.update", "session_id": session.session_id,
            "turn_id": None, "incident_revision": 3, "sequence": sequence, "timestamp": FIXED_NOW,
            "payload": {"incident": INCIDENT_FIXTURE}}


async def _drain(service: MockVoiceService, session) -> list:
    items = []
    async for item in service.events(session):
        items.append(item)
    return items


async def _settle(times: int = 20) -> None:
    for _ in range(times):
        await asyncio.sleep(0)


def _client(session, sequence, kind, turn=None, payload=None):
    return {"protocol_version": "2.0", "type": kind, "session_id": session.session_id, "turn_id": turn,
            "incident_revision": None, "sequence": sequence, "timestamp": FIXED_NOW, "payload": payload or {}}


def test_voice_happy_path_sends_valid_ordered_events_and_audio():
    async def scenario():
        svc = MockVoiceService()
        session = await svc.open_session(SESSION_CONTEXT)
        await svc.handle_event(session, _context_event(session, 0))
        await svc.handle_event(session, _client(session, 1, "audio.start", "T-1",
                                                {"format": "pcm_s16le", "sample_rate_hz": 16000, "channels": 1}))
        await svc.handle_audio(session, bytes(640))
        await svc.handle_event(session, _client(session, 2, "audio.commit", "T-1"))
        await _settle(60)
        await svc.close_session(session, "client_ended")
        return await _drain(svc, session)

    items = asyncio.run(scenario())
    events = [i for i in items if isinstance(i, dict)]
    chunks = [i for i in items if isinstance(i, bytes)]
    for event in events:
        assert_valid_voice(event)
    assert [e["sequence"] for e in events] == list(range(len(events)))  # contiguous server sequence
    kinds = [e["type"] for e in events]
    assert kinds[0] == "session.ready"
    assert {"transcript.final", "observation.proposed", "assistant.text.final", "audio.output.start",
            "audio.output.end", "session.closed"} <= set(kinds)
    assert chunks and all(len(c) == 3200 for c in chunks)
    assert events[-1]["payload"]["reason"] == "client_ended"


def test_voice_rejects_sequence_gaps_double_turns_and_bad_frames():
    async def scenario():
        svc = MockVoiceService(max_frame_bytes=32_000)
        session = await svc.open_session(SESSION_CONTEXT)
        with pytest.raises(VoiceProtocolError):
            await svc.handle_event(session, _client(session, 5, "text.input", payload={"text": "hi"}))
        await svc.handle_event(session, _client(session, 0, "audio.start", "T-1",
                                                {"format": "pcm_s16le", "sample_rate_hz": 16000, "channels": 1}))
        with pytest.raises(VoiceProtocolError):  # second turn while one is open
            await svc.handle_event(session, _client(session, 1, "audio.start", "T-2",
                                                    {"format": "pcm_s16le", "sample_rate_hz": 16000, "channels": 1}))
        with pytest.raises(VoiceProtocolError):  # oversize frame
            await svc.handle_audio(session, bytes(32_002))
        with pytest.raises(VoiceProtocolError):  # odd byte count for 16-bit samples
            await svc.handle_audio(session, bytes(101))
        with pytest.raises(VoiceProtocolError):  # commit for the wrong turn
            await svc.handle_event(session, _client(session, 2, "audio.commit", "T-9"))
        await svc.close_session(session)

    asyncio.run(scenario())


def test_voice_audio_needs_an_open_turn():
    async def scenario():
        svc = MockVoiceService()
        session = await svc.open_session(SESSION_CONTEXT)
        with pytest.raises(VoiceProtocolError):
            await svc.handle_audio(session, bytes(64))
        await svc.close_session(session)

    asyncio.run(scenario())


def test_cancelled_response_sends_no_text_or_audio_after_cancel():
    async def scenario():
        svc = MockVoiceService()
        session = await svc.open_session(SESSION_CONTEXT)
        await svc.handle_event(session, _context_event(session, 0))
        await svc.handle_event(session, _client(session, 1, "text.input", "T-1", {"text": "SYNTHETIC"}))
        await _settle(2)  # let the response start
        active = session.active_response_id
        assert active is not None
        await svc.handle_event(session, _client(session, 2, "response.cancel", payload={"response_id": active}))
        await _settle(60)
        await svc.close_session(session)
        return active, await _drain(svc, session)

    active, items = asyncio.run(scenario())
    events = [i for i in items if isinstance(i, dict)]
    end_index = next((i for i, e in enumerate(events) if e["type"] == "audio.output.end" and e["payload"]["response_id"] == active), None)
    assert end_index is not None, "cancel must end the response"
    after = events[end_index + 1:]
    assert not [e for e in after if e["type"].startswith("assistant.text") or e["payload"].get("response_id") == active]
    assert [e["sequence"] for e in events] == list(range(len(events)))


def test_cancel_before_response_starts_sends_nothing_for_it():
    async def scenario():
        svc = MockVoiceService()
        session = await svc.open_session(SESSION_CONTEXT)
        await svc.handle_event(session, _context_event(session, 0))
        await svc.handle_event(session, _client(session, 1, "text.input", "T-1", {"text": "SYNTHETIC"}))
        active = session.active_response_id
        await svc.handle_event(session, _client(session, 2, "response.cancel", payload={"response_id": active}))
        await _settle(60)
        await svc.close_session(session)
        return active, await _drain(svc, session)

    _active, items = asyncio.run(scenario())
    events = [i for i in items if isinstance(i, dict)]
    assert not [e for e in events if e["type"].startswith("assistant") or e["type"] == "audio.output.start"]
    assert not [i for i in items if isinstance(i, bytes)]


def test_session_end_closes_and_refuses_further_events():
    async def scenario():
        svc = MockVoiceService()
        session = await svc.open_session(SESSION_CONTEXT)
        await svc.handle_event(session, _client(session, 0, "session.end"))
        items = await _drain(svc, session)
        with pytest.raises(VoiceProtocolError):
            await svc.handle_event(session, _client(session, 1, "text.input", payload={"text": "late"}))
        return items

    items = asyncio.run(scenario())
    assert items[-1]["type"] == "session.closed"
    assert_valid_voice(items[-1])


def test_open_session_rejects_bad_context():
    async def scenario():
        svc = MockVoiceService()
        with pytest.raises(VoiceProtocolError):
            await svc.open_session({"language": "fr", "incident_id": INCIDENT})
        with pytest.raises(VoiceProtocolError):
            await svc.open_session({"language": "en", "incident_id": "not-a-uuid"})

    asyncio.run(scenario())


def test_repository_output_is_a_copy_not_shared_state():
    repo = MockHospitalRepository()
    record = repo.get("SYN-H-B")
    record["name"]["en"] = "changed by caller"
    assert repo.get("SYN-H-B")["name"]["en"].startswith("SYNTHETIC SAMPLE")
    copy.deepcopy(record)  # no error
