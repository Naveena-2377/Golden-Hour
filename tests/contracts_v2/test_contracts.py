"""Contract tests for Golden Hour 2.0 (contracts/v2). Owner: both members (shared contract).

Run:  PYTHONPATH=. pytest tests/contracts_v2 -q
Covers: schema validity, OpenAPI validity, positive fixtures, negative cases, synthetic labelling,
TypeScript mirror drift against the JSON Schema, and generator freshness.
"""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from openapi_spec_validator import validate as validate_openapi
from openapi_spec_validator.readers import read_from_filename
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

ROOT = Path(__file__).resolve().parents[2]
CONTRACT = ROOT / "contracts" / "v2"
FIXTURES = CONTRACT / "fixtures"
GENERATOR = ROOT / "scripts" / "v2" / "build_contract_fixtures.py"


def _load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


DOMAIN = _load(CONTRACT / "domain.schema.json")
VOICE = _load(CONTRACT / "voice.schema.json")
REGISTRY = (
    Registry()
    .with_resource("domain.schema.json", Resource.from_contents(DOMAIN, default_specification=DRAFT202012))
    .with_resource("voice.schema.json", Resource.from_contents(VOICE, default_specification=DRAFT202012))
)


def domain_validator(def_name: str) -> Draft202012Validator:
    return Draft202012Validator({"$ref": f"domain.schema.json#/$defs/{def_name}"}, registry=REGISTRY)


def voice_validator() -> Draft202012Validator:
    return Draft202012Validator(VOICE, registry=REGISTRY)


def test_domain_and_voice_schemas_are_valid_draft_2020_12():
    Draft202012Validator.check_schema(DOMAIN)
    Draft202012Validator.check_schema(VOICE)


def test_schema_refs_resolve_inside_domain_file():
    text = (CONTRACT / "domain.schema.json").read_text(encoding="utf-8")
    refs = set(re.findall(r'"\$ref": "#/\$defs/([A-Za-z]+)"', text))
    assert refs, "expected internal references"
    assert sorted(r for r in refs if r not in DOMAIN["$defs"]) == []


def test_openapi_document_is_valid_with_external_refs():
    spec, _ = read_from_filename(str(CONTRACT / "openapi.yaml"))
    validate_openapi(spec, base_uri=(CONTRACT / "openapi.yaml").resolve().as_uri())


def test_openapi_lists_all_nine_rest_endpoints():
    spec, _ = read_from_filename(str(CONTRACT / "openapi.yaml"))
    rest = {(m.upper(), p) for p, ops in spec["paths"].items() for m in ops if m in ("get", "post")}
    expected = {
        ("GET", "/v2/health"), ("GET", "/v2/dataset/manifest"), ("GET", "/v2/assets/{version}/{filename}"),
        ("POST", "/v2/hospitals/nearby"), ("GET", "/v2/hospitals/{hospital_id}"), ("POST", "/v2/assessment"),
        ("POST", "/v2/referrals/evaluate"), ("POST", "/v2/navigation/route"), ("POST", "/v2/guidance"),
    }
    assert expected <= rest
    assert ("GET", "/v2/ws/voice") in rest


POSITIVE = {
    "incident.synthetic.json": "incidentState",
    "referral_result.synthetic.json": "referralResult",
    "nearby_response.synthetic.json": "nearbyResponse",
    "navigation_route.synthetic.json": "navigationRoute",
    "health.synthetic.json": "healthResponse",
    "dataset_manifest.synthetic.json": "datasetManifest",
}


@pytest.mark.parametrize("filename,def_name", sorted(POSITIVE.items()))
def test_positive_fixture_validates(filename, def_name):
    instance = _load(FIXTURES / filename)
    errors = list(domain_validator(def_name).iter_errors(instance))
    assert errors == [], [e.message for e in errors[:3]]


def test_mandatory_scenarios_A_to_H_validate_as_hospitals():
    data = _load(FIXTURES / "scenarios.synthetic.json")
    assert [s["scenario"] for s in data["scenarios"]] == list("ABCDEFGH")
    for s in data["scenarios"]:
        errors = list(domain_validator("hospital").iter_errors(s["hospital"]))
        assert errors == [], (s["scenario"], [e.message for e in errors[:2]])


def test_voice_event_fixtures_validate_and_cover_the_protocol():
    events = _load(FIXTURES / "voice_events.synthetic.json")
    validator = voice_validator()
    for i, event in enumerate(events):
        errors = list(validator.iter_errors(event))
        assert errors == [], (i, event["type"], [e.message for e in errors[:2]])
    seen = {e["type"] for e in events}
    assert {"session.start", "session.ready", "audio.start", "transcript.final", "observation.proposed",
            "observation.confirm", "assistant.text.final", "audio.output.start", "error",
            "session.closed"} <= seen


def test_negative_cases_are_all_rejected():
    cases = _load(FIXTURES / "negative" / "cases.json")["cases"]
    assert len(cases) >= 10
    for case in cases:
        validator = voice_validator() if case["schema"] == "voice" else domain_validator(case["schema"])
        assert list(validator.iter_errors(case["instance"])), f"accepted but must be rejected: {case['name']}"


def test_every_fixture_is_conspicuously_synthetic():
    """Synthetic marker: every root fixture file is named *.synthetic.json, and hospital names say SYNTHETIC.

    IncidentState has no synthetic or demo field on the wire. The filename is the only marker for that file.
    Adding a flag is an open item for the joint M1/M2 freeze (see contracts/v2/README.md).
    """
    root_files = sorted(FIXTURES.glob("*.json"))
    assert root_files, "no fixtures found"
    for path in root_files:
        assert ".synthetic." in path.name, path.name
    data = _load(FIXTURES / "scenarios.synthetic.json")
    assert data["synthetic"] is True
    for s in data["scenarios"]:
        h = s["hospital"]
        assert h["name"]["en"].startswith("SYNTHETIC SAMPLE"), h["hospital_id"]
        assert h["hospital_id"].startswith("SYN-"), h["hospital_id"]


def test_referral_fixture_never_authorizes_destination():
    result = _load(FIXTURES / "referral_result.synthetic.json")
    assert result["destination_authorized"] is False
    assert len(result["backups"]) <= 2


def _ts_interfaces(ts: str) -> dict[str, set[str]]:
    """Parse top-level fields of each exported interface using brace depth (nested objects are skipped)."""
    result: dict[str, set[str]] = {}
    for header in re.finditer(r"export interface (\w+)(?: extends (\w+))?\s*\{", ts):
        name, parent = header.group(1), header.group(2)
        depth, i, body_start = 1, header.end(), header.end()
        while depth:
            ch = ts[i]
            depth += (ch == "{") - (ch == "}")
            i += 1
        body = ts[body_start:i - 1]
        fields: set[str] = set()
        level, statement = 0, ""
        for ch in body:
            if ch == "{":
                level += 1
            elif ch == "}":
                level -= 1
            if level == 0 and ch in ";\n":
                match = re.match(r"\s*(\w+)\??\s*:", statement)
                if match:
                    fields.add(match.group(1))
                statement = ""
            elif level == 0:
                statement += ch
        match = re.match(r"\s*(\w+)\??\s*:", statement)  # last statement may lack a trailing ';'
        if match:
            fields.add(match.group(1))
        if parent == "Coordinates":
            fields |= {"lat", "lon"}
        result[name] = fields
    return result


def test_typescript_mirror_matches_json_schema_top_level_fields():
    """Field-by-field drift guard between api.types.ts and the JSON Schema definitions."""
    ts = (CONTRACT / "api.types.ts").read_text(encoding="utf-8")
    interfaces = _ts_interfaces(ts)

    mapping = {
        "Coordinates": "coordinates", "GeoFix": "geoFix", "LocalizedText": "localizedText",
        "EvidenceRecord": "evidenceRecord", "Observation": "observation", "Patient": "patient",
        "TransportState": "transportState", "IncidentState": "incidentState", "ServiceSchedule": "serviceSchedule",
        "HospitalCapability": "hospitalCapability", "AvailabilityRecord": "availabilityRecord",
        "Hospital": "hospital", "CareProfile": "careProfile", "RouteEstimate": "routeEstimate",
        "ReferralCandidate": "referralCandidate", "ReferralResult": "referralResult",
        "NavigationRequest": "navigationRequest", "RouteManeuver": "routeManeuver",
        "NavigationRoute": "navigationRoute", "GuidanceItem": "guidanceItem", "HandoverReport": "handoverReport",
        "DatasetManifest": "datasetManifest", "NearbyRequest": "nearbyRequest", "NearbyResponse": "nearbyResponse",
        "HospitalDetailsResponse": "hospitalDetailsResponse", "AssessmentRequest": "assessmentRequest",
        "AssessmentResponse": "assessmentResponse", "ReferralRequest": "referralRequest",
        "GuidanceRequest": "guidanceRequest", "GuidanceResponse": "guidanceResponse",
        "HealthResponse": "healthResponse", "ApiError": "apiError",
    }
    problems = []
    for ts_name, def_name in mapping.items():
        if ts_name not in interfaces:
            problems.append(f"TS interface missing: {ts_name}")
            continue
        schema_fields = set(DOMAIN["$defs"][def_name]["properties"])
        if interfaces[ts_name] != schema_fields:
            problems.append(f"{ts_name}: TS-only {sorted(interfaces[ts_name] - schema_fields)}, "
                            f"schema-only {sorted(schema_fields - interfaces[ts_name])}")
    assert problems == []


def test_fixture_generator_output_is_current(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("build_contract_fixtures", GENERATOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "OUT", tmp_path)
    module.main()
    for generated in tmp_path.rglob("*.json"):
        committed = FIXTURES / generated.relative_to(tmp_path)
        assert committed.read_text(encoding="utf-8") == generated.read_text(encoding="utf-8"), generated.name
