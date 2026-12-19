"""Tests for config/v2 vocabulary files. MOCK vocabulary, NOT CLINICAL.

Runs the checks in scripts/v2/validate_vocab.py. Negative tests show the checks fire on bad data.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
VALIDATOR = ROOT / "scripts" / "v2" / "validate_vocab.py"
FIXTURES = ROOT / "contracts" / "v2" / "fixtures"
CSV_PATH = ROOT / "data" / "statewide" / "raw" / "tpa-hospitals-2026-12-19.csv"

_spec = importlib.util.spec_from_file_location("validate_vocab", VALIDATOR)
assert _spec is not None and _spec.loader is not None
vv = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = vv  # dataclasses need the module registered before exec
_spec.loader.exec_module(vv)

# Capability codes named in docs/v2/04_DATA_CONTRACT.md section 4 (non-specialty categories).
CONTRACT_CODES = {
    "emergency_department", "trauma_care", "resuscitation", "emergency_surgery",
    "ambulance_service", "interhospital_transfer",
    "ct", "mri", "xray", "ultrasound", "ventilator", "defibrillator", "patient_monitor", "ecg",
    "dialysis_machine", "cath_lab", "ct_angiography", "c_arm", "oxygen_supply",
    "icu", "nicu", "picu", "operating_theatre", "emergency_ward", "burns_unit", "isolation_ward",
    "laboratory", "oxygen_infrastructure",
    "blood_bank", "blood_storage", "component_separation",
}
SPECIALTY_EXTRAS = {"anaesthesia", "emergency_medicine", "critical_care"}


@pytest.fixture(scope="module")
def docs() -> dict[str, Any]:
    loaded, errors = vv.load_documents()
    assert errors == []
    return loaded


def _fixture_objects() -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            found.append(node)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    for path in sorted(FIXTURES.glob("*.json")):
        walk(json.loads(path.read_text(encoding="utf-8")))
    return found


def test_all_files_parse(docs: dict[str, Any]) -> None:
    assert set(docs) == set(vv.FILES)


def test_full_validation_has_no_errors() -> None:
    report = vv.validate()
    assert report.errors == []
    assert report.counts["files_parsed"] == "5/5"


def test_codes_match_patterns(docs: dict[str, Any]) -> None:
    for entry in docs["observations.yaml"]["observations"]:
        assert vv.CODE_RE.match(entry["code"]), entry["code"]
    for entry in docs["capabilities.yaml"]["capabilities"]:
        assert vv.CODE_RE.match(entry["code"]), entry["code"]
    for question in docs["questions.yaml"]["questions"]:
        assert vv.QUESTION_ID_RE.match(question["id"]), question["id"]
        assert question["id"].startswith("Q_")


def test_no_duplicate_codes(docs: dict[str, Any]) -> None:
    assert vv.check_observations(docs) == []
    assert vv.check_capabilities(docs) == []
    assert vv.check_questions(docs) == []
    assert vv.check_alias_targets(docs) == []


def test_alias_targets_exist(docs: dict[str, Any]) -> None:
    assert vv.check_alias_targets(docs) == []


def test_facility_types_in_dataset_enum(docs: dict[str, Any]) -> None:
    assert vv.check_registry_types(docs) == []


def test_question_references_exist(docs: dict[str, Any]) -> None:
    assert vv.check_questions(docs) == []


def test_critical_observations_have_questions(docs: dict[str, Any]) -> None:
    assert vv.check_critical_have_questions(docs) == []
    critical = [o["code"] for o in docs["observations.yaml"]["observations"] if o["critical"]]
    assert critical, "expected at least one critical observation"


def test_capability_categories_allowed(docs: dict[str, Any]) -> None:
    assert vv.check_capabilities(docs) == []


def test_contract_capability_codes_present(docs: dict[str, Any]) -> None:
    codes = vv.capability_codes(docs)
    assert CONTRACT_CODES <= codes
    assert SPECIALTY_EXTRAS <= vv.specialty_codes(docs)


def test_tpa_flag_count_is_40(docs: dict[str, Any]) -> None:
    flags = [r["source_flag"] for r in docs["aliases.yaml"]["tpa_flags"]]
    assert len(flags) == 40
    assert len(set(flags)) == 40


def test_tpa_flags_match_csv_header(docs: dict[str, Any]) -> None:
    if not CSV_PATH.is_file():
        pytest.skip(f"CSV header check skipped: {CSV_PATH} not found")
    errors, _ = vv.check_tpa_flags(docs, CSV_PATH)
    assert errors == []


def test_fixture_observation_codes_exist(docs: dict[str, Any]) -> None:
    known = vv.observation_codes(docs)
    used: set[str] = set()
    for node in _fixture_objects():
        if "observation_id" in node and isinstance(node.get("code"), str):
            used.add(node["code"])
        for code in node.get("missing_observation_codes", []) or []:
            used.add(code)
    assert used, "no observation codes found in fixtures"
    assert used <= known, f"fixture codes missing from observations.yaml: {sorted(used - known)}"


def test_fixture_capability_codes_exist(docs: dict[str, Any]) -> None:
    known = vv.capability_codes(docs)
    used: set[str] = set()
    for node in _fixture_objects():
        if isinstance(node.get("capability_code"), str):
            used.add(node["capability_code"])
    assert used <= known, f"fixture capability codes missing: {sorted(used - known)}"


def test_rules_version_matches_mock_service(docs: dict[str, Any]) -> None:
    assert vv.check_rules(docs) == []
    services = (ROOT / "core_v2" / "mocks" / "services.py").read_text(encoding="utf-8")
    mock_version = re.search(r'^MOCK_RULES_VERSION\s*=\s*"([^"]+)"', services, re.MULTILINE)
    assert mock_version is not None
    assert docs["rules.yaml"]["version"]["rules_version"] == mock_version.group(1)


def test_rules_are_demo_only_and_not_clinical(docs: dict[str, Any]) -> None:
    version = docs["rules.yaml"]["version"]
    assert version["status"] == "demo_only"
    assert version["statement"] == "NOT CLINICAL"
    assert "not assigned" in version["clinical_review"]


def test_every_question_has_tamil_and_tanglish_drafts(docs: dict[str, Any]) -> None:
    for question in docs["questions.yaml"]["questions"]:
        assert question["prompt"]["ta"], f"{question['id']} has no Tamil prompt"
        assert question["prompt"]["tanglish"], f"{question['id']} has no Tanglish prompt"


# ---- negative tests: the checks must fire on bad input -----------------------------------


def test_duplicate_observation_code_is_caught(docs: dict[str, Any]) -> None:
    bad = copy.deepcopy(docs)
    bad["observations.yaml"]["observations"].append(copy.deepcopy(bad["observations.yaml"]["observations"][0]))
    assert any("duplicate observation" in e for e in vv.check_observations(bad))


def test_bad_observation_pattern_is_caught(docs: dict[str, Any]) -> None:
    bad = copy.deepcopy(docs)
    bad["observations.yaml"]["observations"][0]["code"] = "Breathing-Difficulty"
    assert any("does not match pattern" in e for e in vv.check_observations(bad))


def test_unknown_alias_target_is_caught(docs: dict[str, Any]) -> None:
    bad = copy.deepcopy(docs)
    bad["aliases.yaml"]["tpa_flags"][0]["target"] = "no_such_specialty"
    assert any("not a capability or specialty" in e for e in vv.check_alias_targets(bad))


def test_unknown_question_observation_is_caught(docs: dict[str, Any]) -> None:
    bad = copy.deepcopy(docs)
    bad["questions.yaml"]["questions"][0]["observation"] = "no_such_observation"
    assert any("unknown observation" in e for e in vv.check_questions(bad))


def test_critical_without_question_is_caught(docs: dict[str, Any]) -> None:
    bad = copy.deepcopy(docs)
    bad["questions.yaml"]["questions"] = []
    assert any("has no question" in e for e in vv.check_critical_have_questions(bad))


def test_bad_capability_category_is_caught(docs: dict[str, Any]) -> None:
    bad = copy.deepcopy(docs)
    bad["capabilities.yaml"]["capabilities"][0]["category"] = "hardware"
    assert any("not in allowed categories" in e for e in vv.check_capabilities(bad))


def test_tpa_flag_name_mismatch_is_caught(docs: dict[str, Any]) -> None:
    if not CSV_PATH.is_file():
        pytest.skip(f"CSV header check skipped: {CSV_PATH} not found")
    bad = copy.deepcopy(docs)
    bad["aliases.yaml"]["tpa_flags"][0]["source_flag"] = "Bariatric_Surgery"
    errors, _ = vv.check_tpa_flags(bad, CSV_PATH)
    assert errors
