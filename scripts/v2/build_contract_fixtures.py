"""Generate the synthetic v2 contract fixtures under contracts/v2/fixtures/.

Every hospital here is fictional ("SYNTHETIC SAMPLE") and carries synthetic IDs (SYN-*).
Coordinates are placeholders, not real facilities. Nothing here is clinical or operational data.

Run:  python scripts/v2/build_contract_fixtures.py
Output is deterministic. CI runs the check in tests/contracts_v2 to catch drift.

Owner: both members (contracts/v2 is shared). Mandatory scenarios A to H come from the
engineering specification in the v2 plans (section 9).
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "contracts" / "v2" / "fixtures"

TS = "2026-12-19T10:00:00Z"
TS_LATER = "2026-12-19T10:05:00Z"
INCIDENT = "3f2a9c1e-7b4d-4e8a-9c2f-1a5b6c7d8e90"
DATASET = "statewide-001"
RULES = "2.0-draft-001"
EV = ["EV-SYN-001"]


def ev(evidence_id: str, name: str, verification: str = "documented") -> dict:
    return {"evidence_id": evidence_id, "source_name": f"SYNTHETIC source {name}", "source_url": None,
            "retrieved_at": TS, "published_at": None, "verified_at": None, "verification": verification}


EVIDENCE = [
    ev("EV-SYN-001", "registry row 1"),
    ev("EV-SYN-002", "outage notice", "documented"),
    ev("EV-SYN-003", "conflicting listing", "conflicting"),
]


def cap(code: str, status: str, qty=None, schedule=None, evidence=None) -> dict:
    return {"capability_code": code, "status": status, "quantity": qty, "schedule": schedule,
            "evidence_ids": list(evidence if evidence is not None else EV)}


def sched(weekday: int, opens: str, closes: str) -> dict:
    return {"timezone": "Asia/Kolkata", "always_open": False,
            "weekly_hours": [{"weekday": weekday, "opens_at": opens, "closes_at": closes}],
            "evidence_ids": list(EV)}


def hospital(hid: str, label: str, lat, lon, caps, avail=None, verified=True) -> dict:
    return {
        "hospital_id": hid,
        "name": {"en": f"SYNTHETIC SAMPLE {label}", "ta": None},
        "district": "SYNTHETIC DISTRICT",
        "address": None,
        "coordinates": None if lat is None else {"lat": lat, "lon": lon},
        "entrance_coordinates": None,
        "coordinates_verified": verified,
        "ownership": "gov",
        "emergency_phone": None,
        "phone_verified": False,
        "capabilities": caps,
        "availability": list(avail or []),
        "designations": [{"scheme": "SYNTHETIC-SCHEME", "level": 2, "evidence_ids": list(EV)}],
        "evidence_ids": list(EV),
    }


# Mandatory scenarios A to H (plan section 9). Each record says what the engine must do.
ED_NIGHT = sched(1, "20:00", "08:00")  # overnight interval, Asia/Kolkata
SCENARIOS = [
    {"scenario": "A", "title": "Nearby hospital missing a required capability",
     "expected_outcome": "excluded: ct status absent with evidence",
     "hospital": hospital("SYN-H-A", "A", 13.000, 80.200,
                          [cap("emergency_department", "documented"), cap("ct", "absent", evidence=["EV-SYN-001"])])},
    {"scenario": "B", "title": "Documented compatible hospital, overnight emergency schedule",
     "expected_outcome": "candidate: all required capabilities documented; ED schedule overnight",
     "hospital": hospital("SYN-H-B", "B", 13.010, 80.210,
                          [cap("emergency_department", "documented", schedule=ED_NIGHT),
                           cap("ct", "documented", qty=1)])},
    {"scenario": "C", "title": "Compatible but readiness unconfirmed",
     "expected_outcome": "candidate with availability unknown; never treated as accepted",
     "hospital": hospital("SYN-H-C", "C", 13.020, 80.220,
                          [cap("emergency_department", "documented"), cap("ct", "documented", qty=1)],
                          avail=[{"capability_code": "ct", "status": "unknown", "reported_at": None,
                                  "expires_at": None, "evidence_ids": []}])},
    {"scenario": "D", "title": "Relevant outage with a valid expiry",
     "expected_outcome": "excluded: ct unavailable until expires_at",
     "hospital": hospital("SYN-H-D", "D", 13.030, 80.230,
                          [cap("emergency_department", "documented"), cap("ct", "documented", qty=1)],
                          avail=[{"capability_code": "ct", "status": "unavailable",
                                  "reported_at": "2026-12-19T09:00:00Z", "expires_at": "2026-12-19T13:00:00Z",
                                  "evidence_ids": ["EV-SYN-002"]}])},
    {"scenario": "E", "title": "Compatible but unreachable by road",
     "expected_outcome": "excluded with warning: routing_unreachable for this origin",
     "hospital": hospital("SYN-H-E", "E", 13.040, 80.240,
                          [cap("emergency_department", "documented"), cap("ct", "documented", qty=1)])},
    {"scenario": "F", "title": "Unknown coordinates",
     "expected_outcome": "listed in directory only; never routed",
     "hospital": hospital("SYN-H-F", "F", None, None,
                          [cap("emergency_department", "documented"), cap("ct", "documented", qty=1)],
                          verified=False)},
    {"scenario": "G", "title": "Another compatible candidate",
     "expected_outcome": "candidate used as first backup",
     "hospital": hospital("SYN-H-G", "G", 13.050, 80.250,
                          [cap("emergency_department", "documented"), cap("ct", "documented", qty=1)])},
    {"scenario": "H", "title": "Conflicting capability data",
     "expected_outcome": "ct is conflicting, never positive; excluded from primary",
     "hospital": hospital("SYN-H-H", "H", 13.060, 80.260,
                          [cap("emergency_department", "documented"),
                           cap("ct", "conflicting", evidence=["EV-SYN-003"])])},
]


def candidate(h: dict, reason: str, avail: str = "unknown") -> dict:
    matched = [c["capability_code"] for c in h["capabilities"] if c["status"] == "documented"]
    return {
        "hospital_id": h["hospital_id"],
        "hospital_name": copy.deepcopy(h["name"]),
        "coordinates": copy.deepcopy(h["coordinates"]),
        "route": {"duration_s": 1320, "distance_m": 18400, "calculated_at": TS,
                  "estimated_arrival_at": TS_LATER, "engine": "osrm", "traffic_aware": False},
        "matched_capabilities": matched,
        "missing_capabilities": [],
        "unknown_capabilities": [],
        "availability_status": avail,
        "evidence_ids": list(EV),
        "reason_codes": [reason],
        "warnings": ["SYNTHETIC fixture: route values are placeholders"],
    }


def write(name: str, data) -> None:
    path = OUT / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def main() -> None:
    by_id = {s["scenario"]: s["hospital"] for s in SCENARIOS}

    write("scenarios.synthetic.json", {
        "synthetic": True, "dataset_version": DATASET, "evidence": EVIDENCE, "scenarios": SCENARIOS})

    write("incident.synthetic.json", {
        "incident_id": INCIDENT, "revision": 3, "created_at": TS, "updated_at": TS_LATER, "language": "tanglish",
        "incident_location": {"lat": 13.000, "lon": 80.200, "accuracy_m": 12.5, "heading_deg": None,
                              "captured_at": TS, "source": "gps"},
        "current_location": {"lat": 13.004, "lon": 80.203, "accuracy_m": 18.0, "heading_deg": 90.0,
                             "captured_at": TS_LATER, "source": "gps"},
        "patients": [{"patient_id": "P1", "age_group": "adult", "observations": [
            {"observation_id": "O-1", "code": "breathing_difficulty", "value": True, "status": "reported",
             "source": "voice", "observed_at": TS}]}],
        "patient_count": 1,
        "transport": {"status": "contact_attempted", "source": "user_reported", "mode": "undecided",
                      "destination_hospital_id": None, "updated_at": TS_LATER},
    })

    write("referral_result.synthetic.json", {
        "incident_id": INCIDENT, "incident_revision": 3, "patient_id": "P1", "status": "candidates_found",
        "primary": candidate(by_id["B"], "SYN_NEAREST_COMPATIBLE"),
        "backups": [candidate(by_id["G"], "SYN_NEXT_COMPATIBLE"), candidate(by_id["C"], "SYN_UNCONFIRMED_READINESS")],
        "destination_authorized": False, "generated_at": TS_LATER, "dataset_version": DATASET,
        "rules_version": RULES, "demo": True,
    })

    write("nearby_response.synthetic.json", {
        "hospitals": [by_id["B"], by_id["G"], by_id["F"]], "search_complete": True,
        "dataset_version": DATASET,
        "warnings": ["Informational directory search, not a clinical referral", "SYNTHETIC fixture"],
    })

    write("navigation_route.synthetic.json", {
        "route_id": "RT-SYN-1", "destination_hospital_id": "SYN-H-B",
        "geometry": {"type": "LineString", "coordinates": [[80.200, 13.000], [80.205, 13.002], [80.210, 13.010]]},
        "estimate": {"duration_s": 1320, "distance_m": 18400, "calculated_at": TS,
                     "estimated_arrival_at": TS_LATER, "engine": "osrm", "traffic_aware": False},
        "maneuvers": [{"instruction_code": "turn_left", "road_name": None, "distance_m": 120,
                       "duration_s": 20, "location": {"lat": 13.002, "lon": 80.205}}],
        "generated_at": TS, "warnings": ["SYNTHETIC fixture: geometry is a placeholder, not a road route"],
    })

    write("health.synthetic.json", {
        "status": "degraded", "api_version": "2.0", "dataset_version": DATASET,
        "services": {"database": "ready", "routing": "not_configured", "voice": "mock"},
    })

    write("dataset_manifest.synthetic.json", {
        "version": DATASET, "schema_version": "2.0.0", "generated_at": TS, "source_cutoff": None,
        "hospital_count": len(SCENARIOS), "district_count": 1, "synthetic": True, "demo": True, "assets": [],
    })

    sid = "VS-SYN-1"
    voice = [
        {"protocol_version": "2.0", "type": "session.start", "session_id": None, "turn_id": None,
         "incident_revision": None, "sequence": 0, "timestamp": TS,
         "payload": {"language": "tanglish", "incident_id": INCIDENT}},
        {"protocol_version": "2.0", "type": "session.ready", "session_id": sid, "turn_id": None,
         "incident_revision": None, "sequence": 0, "timestamp": TS,
         "payload": {"supported_input_formats": ["pcm_s16le"], "supported_output_formats": ["pcm_s16le"]}},
        {"protocol_version": "2.0", "type": "audio.start", "session_id": sid, "turn_id": "T-1",
         "incident_revision": 3, "sequence": 1, "timestamp": TS,
         "payload": {"format": "pcm_s16le", "sample_rate_hz": 16000, "channels": 1}},
        {"protocol_version": "2.0", "type": "transcript.partial", "session_id": sid, "turn_id": "T-1",
         "incident_revision": 3, "sequence": 2, "timestamp": TS, "payload": {"text": "SYNTHETIC partial"}},
        {"protocol_version": "2.0", "type": "transcript.final", "session_id": sid, "turn_id": "T-1",
         "incident_revision": 3, "sequence": 3, "timestamp": TS, "payload": {"text": "SYNTHETIC final"}},
        {"protocol_version": "2.0", "type": "audio.commit", "session_id": sid, "turn_id": "T-1",
         "incident_revision": 3, "sequence": 4, "timestamp": TS, "payload": {}},
        {"protocol_version": "2.0", "type": "observation.proposed", "session_id": sid, "turn_id": "T-1",
         "incident_revision": 3, "sequence": 5, "timestamp": TS,
         "payload": {"patient_id": "P1", "observations": [
             {"observation_id": "O-1", "code": "breathing_difficulty", "value": True, "status": "reported",
              "source": "voice", "observed_at": TS}]}},
        {"protocol_version": "2.0", "type": "observation.confirm", "session_id": sid, "turn_id": None,
         "incident_revision": 3, "sequence": 6, "timestamp": TS,
         "payload": {"patient_id": "P1", "observations": [
             {"observation_id": "O-1", "code": "breathing_difficulty", "value": True, "status": "confirmed",
              "source": "voice", "observed_at": TS}]}},
        {"protocol_version": "2.0", "type": "assistant.text.delta", "session_id": sid, "turn_id": None,
         "incident_revision": 3, "sequence": 7, "timestamp": TS,
         "payload": {"response_id": "R-1", "text": "SYNTHETIC reviewed sentence"}},
        {"protocol_version": "2.0", "type": "assistant.text.final", "session_id": sid, "turn_id": None,
         "incident_revision": 3, "sequence": 8, "timestamp": TS,
         "payload": {"response_id": "R-1", "text": "SYNTHETIC reviewed sentence"}},
        {"protocol_version": "2.0", "type": "audio.output.start", "session_id": sid, "turn_id": None,
         "incident_revision": 3, "sequence": 9, "timestamp": TS,
         "payload": {"response_id": "R-1", "format": "pcm_s16le", "sample_rate_hz": 16000, "channels": 1}},
        {"protocol_version": "2.0", "type": "audio.output.end", "session_id": sid, "turn_id": None,
         "incident_revision": 3, "sequence": 10, "timestamp": TS, "payload": {"response_id": "R-1"}},
        {"protocol_version": "2.0", "type": "error", "session_id": sid, "turn_id": None,
         "incident_revision": 3, "sequence": 11, "timestamp": TS,
         "payload": {"error": {"code": "PROVIDER_UNAVAILABLE", "message": "Voice provider unavailable",
                               "retryable": True, "request_id": "req-syn-1"}, "recoverable": True}},
        {"protocol_version": "2.0", "type": "session.closed", "session_id": sid, "turn_id": None,
         "incident_revision": 3, "sequence": 12, "timestamp": TS, "payload": {"reason": "client_ended"}},
    ]
    write("voice_events.synthetic.json", voice)

    referral_ok = {
        "incident_id": INCIDENT, "incident_revision": 3, "patient_id": "P1",
        "patient": {"patient_id": "P1", "age_group": "adult", "observations": []},
        "origin": {"lat": 13.000, "lon": 80.200, "accuracy_m": 12.5, "heading_deg": None,
                   "captured_at": TS, "source": "gps"},
        "dataset_version": DATASET, "rules_version": RULES,
    }
    negative = [
        {"name": "referral request supplies care requirements", "schema": "referralRequest",
         "instance": {**referral_ok, "required_capabilities": ["ct"]}},
        {"name": "referral result sets destination_authorized true", "schema": "referralResult",
         "instance": {**json.loads((OUT / "referral_result.synthetic.json").read_text(encoding="utf-8")),
                      "destination_authorized": True}},
        {"name": "referral result has three backups", "schema": "referralResult",
         "instance": {**json.loads((OUT / "referral_result.synthetic.json").read_text(encoding="utf-8")),
                      "backups": [candidate(by_id["G"], "X")] * 3}},
        {"name": "latitude out of range", "schema": "coordinates", "instance": {"lat": 91, "lon": 80.2}},
        {"name": "overnight schedule with impossible time", "schema": "serviceSchedule",
         "instance": {"timezone": "Asia/Kolkata", "always_open": False,
                      "weekly_hours": [{"weekday": 1, "opens_at": "25:00", "closes_at": "08:00"}],
                      "evidence_ids": []}},
        {"name": "hospital id with spaces", "schema": "stableId", "instance": "bad id"},
        {"name": "health service state not in enum", "schema": "healthResponse",
         "instance": {"status": "ok", "api_version": "2.0", "dataset_version": DATASET,
                      "services": {"database": "ok", "routing": "ready", "voice": "ready"}}},
        {"name": "voice text over 2000 characters", "schema": "voice", "instance": {
            "protocol_version": "2.0", "type": "text.input", "session_id": "VS-SYN-1", "turn_id": None,
            "incident_revision": 3, "sequence": 1, "timestamp": TS, "payload": {"text": "x" * 2001}}},
        {"name": "voice audio at 44.1 kHz", "schema": "voice", "instance": {
            "protocol_version": "2.0", "type": "audio.start", "session_id": "VS-SYN-1", "turn_id": "T-1",
            "incident_revision": 3, "sequence": 1, "timestamp": TS,
            "payload": {"format": "pcm_s16le", "sample_rate_hz": 44100, "channels": 1}}},
        {"name": "voice event type not in protocol", "schema": "voice", "instance": {
            "protocol_version": "2.0", "type": "audio.stream", "session_id": "VS-SYN-1", "turn_id": None,
            "incident_revision": None, "sequence": 1, "timestamp": TS, "payload": {}}},
    ]
    write("negative/cases.json", {
        "note": "Each instance must FAIL validation against the named schema. Schema names are $defs keys "
                "in domain.schema.json, or 'voice' for voice.schema.json.",
        "cases": negative})


if __name__ == "__main__":
    main()
    print("fixtures written to", OUT.relative_to(ROOT))
