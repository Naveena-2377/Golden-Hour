#!/usr/bin/env python3
"""Validate the Golden Hour 2.0 vocabulary files in config/v2.

MOCK vocabulary for the prototype. NOT CLINICAL. Approved by lead engineer 2026-12-19 for
prototype only; no clinical approval.

Checks: YAML parses; code patterns; no duplicate codes; alias targets exist; question
references exist; every critical observation has a question; capability categories are
allowed; the 40 TPA flag names in aliases equal the CSV header (csv module); registry
facility types map to the dataset facility_type enum; rule references exist.

Usage: python scripts/v2/validate_vocab.py   (exit 0 = no errors, 1 = errors found)
"""

from __future__ import annotations

import csv
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config" / "v2"
CSV_PATH = ROOT / "data" / "statewide" / "raw" / "tpa-hospitals-2026-12-19.csv"
DATASET_SCHEMA = ROOT / "contracts" / "v2" / "dataset.schema.json"
DOMAIN_SCHEMA = ROOT / "contracts" / "v2" / "domain.schema.json"
SERVICES_PY = ROOT / "core_v2" / "mocks" / "services.py"

FILES = ("observations.yaml", "capabilities.yaml", "questions.yaml", "rules.yaml", "aliases.yaml")
CODE_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
QUESTION_ID_RE = re.compile(r"^Q_[A-Z][A-Z0-9_]{0,63}$")
RULE_ID_RE = re.compile(r"^MOCK-R[0-9]+$")
TPA_FLAG_COUNT = 40
TPA_HEADER_ANCHOR = "grade"  # the 40 flag columns follow this header column


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    counts: dict[str, Any] = field(default_factory=dict)


def load_documents(config_dir: Path = CONFIG_DIR) -> tuple[dict[str, Any], list[str]]:
    """Parse every vocabulary YAML file. Returns (documents keyed by file name, errors)."""
    docs: dict[str, Any] = {}
    errors: list[str] = []
    for name in FILES:
        path = config_dir / name
        if not path.is_file():
            errors.append(f"{name}: file missing")
            continue
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (yaml.YAMLError, UnicodeDecodeError) as exc:
            errors.append(f"{name}: does not parse: {exc}")
            continue
        if not isinstance(data, dict):
            errors.append(f"{name}: top level must be a mapping")
            continue
        docs[name] = data
    return docs, errors


def _list(docs: dict[str, Any], name: str, key: str, errors: list[str]) -> list[Any]:
    value = docs.get(name, {}).get(key)
    if not isinstance(value, list):
        errors.append(f"{name}: '{key}' must be a list")
        return []
    return value


def _dup_check(label: str, codes: list[str]) -> list[str]:
    seen: set[str] = set()
    errors = []
    for code in codes:
        if code in seen:
            errors.append(f"duplicate {label} code: {code}")
        seen.add(code)
    return errors


def observation_codes(docs: dict[str, Any]) -> set[str]:
    return {o["code"] for o in _list(docs, "observations.yaml", "observations", []) if isinstance(o, dict) and "code" in o}


def capability_entries(docs: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for c in _list(docs, "capabilities.yaml", "capabilities", []) if isinstance(c, dict)]


def capability_codes(docs: dict[str, Any]) -> set[str]:
    return {c["code"] for c in capability_entries(docs) if "code" in c}


def specialty_codes(docs: dict[str, Any]) -> set[str]:
    return {c["code"] for c in capability_entries(docs) if c.get("category") == "specialty"}


def question_ids(docs: dict[str, Any]) -> set[str]:
    return {q["id"] for q in _list(docs, "questions.yaml", "questions", []) if isinstance(q, dict) and "id" in q}


def check_observations(docs: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    vocab = docs.get("observations.yaml", {})
    statuses = set(vocab.get("statuses", []))
    value_types = set(vocab.get("value_types", []))
    if not statuses or not value_types:
        errors.append("observations.yaml: 'statuses' and 'value_types' must be non-empty lists")
    entries = _list(docs, "observations.yaml", "observations", errors)
    codes: list[str] = []
    for entry in entries:
        if not isinstance(entry, dict):
            errors.append("observations.yaml: entry is not a mapping")
            continue
        code = entry.get("code")
        label = f"observation {code!r}"
        if not isinstance(code, str) or not CODE_RE.match(code):
            errors.append(f"observation code does not match pattern: {code!r}")
            continue
        codes.append(code)
        label_map = entry.get("label") or {}
        if not isinstance(label_map, dict) or not str(label_map.get("en", "")).strip():
            errors.append(f"{label}: label.en is required")
        if "ta" not in label_map:
            errors.append(f"{label}: label.ta key is required (may be empty)")
        elif not str(label_map.get("ta") or "").strip() and entry.get("ta_status") != "draft":
            errors.append(f"{label}: empty label.ta must be marked ta_status: draft")
        vtype = entry.get("value_type")
        if vtype not in value_types:
            errors.append(f"{label}: value_type {vtype!r} not in {sorted(value_types)}")
        allowed = entry.get("allowed_values")
        if vtype == "enum":
            if not isinstance(allowed, list) or not allowed:
                errors.append(f"{label}: enum needs a non-empty allowed_values list")
        elif allowed is not None:
            errors.append(f"{label}: allowed_values only applies to enum")
        if vtype == "number" and entry.get("unit") is None:
            errors.append(f"{label}: number observations need a unit")
        obs_statuses = entry.get("allowed_statuses")
        if not isinstance(obs_statuses, list) or not obs_statuses:
            errors.append(f"{label}: allowed_statuses must be a non-empty list")
        elif not set(obs_statuses) <= statuses:
            errors.append(f"{label}: allowed_statuses outside vocabulary: {sorted(set(obs_statuses) - statuses)}")
        if not isinstance(entry.get("critical"), bool):
            errors.append(f"{label}: critical must be true or false")
    errors += _dup_check("observation", codes)
    return errors


def check_capabilities(docs: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    allowed = set(docs.get("capabilities.yaml", {}).get("allowed_categories", []))
    if not allowed:
        errors.append("capabilities.yaml: allowed_categories must be a non-empty list")
    codes: list[str] = []
    for entry in capability_entries(docs):
        code = entry.get("code")
        label = f"capability {code!r}"
        if not isinstance(code, str) or not CODE_RE.match(code):
            errors.append(f"capability code does not match pattern: {code!r}")
            continue
        codes.append(code)
        if entry.get("category") not in allowed:
            errors.append(f"{label}: category {entry.get('category')!r} not in allowed categories")
        label_map = entry.get("label") or {}
        if not isinstance(label_map, dict) or not str(label_map.get("en", "")).strip():
            errors.append(f"{label}: label.en is required")
        if "ta" not in label_map:
            errors.append(f"{label}: label.ta key is required")
        if entry.get("evidence_required") is not True:
            errors.append(f"{label}: evidence_required must be true")
        if not str(entry.get("description", "")).strip():
            errors.append(f"{label}: description is required")
    errors += _dup_check("capability/specialty", codes)
    return errors


def check_alias_targets(docs: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    known = capability_codes(docs)
    seen: list[str] = []
    for row in _list(docs, "aliases.yaml", "tpa_flags", errors):
        if not isinstance(row, dict):
            errors.append("aliases.yaml: tpa_flags entry is not a mapping")
            continue
        flag = row.get("source_flag")
        seen.append(str(flag))
        if not isinstance(flag, str) or not CODE_RE.match(flag):
            errors.append(f"aliases.yaml: source_flag does not match pattern: {flag!r}")
        target = row.get("target")
        if target is not None and target not in known:
            errors.append(f"aliases.yaml: target {target!r} for {flag!r} is not a capability or specialty code")
        if row.get("status") != "proposed":
            errors.append(f"aliases.yaml: {flag!r} must be status: proposed")
        if not isinstance(row.get("confirm_abbreviation"), bool):
            errors.append(f"aliases.yaml: {flag!r} needs confirm_abbreviation true/false")
    errors += _dup_check("TPA source_flag", seen)
    return errors


def check_registry_types(docs: dict[str, Any], dataset_schema: Path = DATASET_SCHEMA) -> list[str]:
    errors: list[str] = []
    try:
        schema = json.loads(dataset_schema.read_text(encoding="utf-8"))
        enum = set(schema["$defs"]["hospital"]["properties"]["facility_type"]["enum"])
    except (OSError, KeyError, json.JSONDecodeError) as exc:
        return [f"facility_type enum could not be read from {dataset_schema.name}: {exc}"]
    keys: list[tuple[str, str]] = []
    for row in _list(docs, "aliases.yaml", "registry_facility_types", errors):
        if not isinstance(row, dict):
            errors.append("aliases.yaml: registry_facility_types entry is not a mapping")
            continue
        if row.get("facility_type") not in enum:
            errors.append(f"aliases.yaml: facility_type {row.get('facility_type')!r} not in dataset enum")
        if not isinstance(row.get("registry_type"), str) or not row["registry_type"].strip():
            errors.append("aliases.yaml: registry_type is required")
        keys.append((str(row.get("registry_type", "")), str(row.get("registry_specify", ""))))
    if len(set(keys)) != len(keys):
        errors.append("aliases.yaml: duplicate (registry_type, registry_specify) pair")
    return errors


def read_csv_flags(csv_path: Path = CSV_PATH) -> list[str]:
    """Return the TPA flag column names from the CSV header (columns after 'grade')."""
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        header = next(csv.reader(handle))
    return header[header.index(TPA_HEADER_ANCHOR) + 1 :]


def check_tpa_flags(docs: dict[str, Any], csv_path: Path = CSV_PATH) -> tuple[list[str], list[str]]:
    """Return (errors, skipped messages). Skips with a message when the CSV is missing."""
    if not csv_path.is_file():
        return [], [f"TPA header check skipped: {csv_path} not found"]
    flags = read_csv_flags(csv_path)
    errors: list[str] = []
    if len(flags) != TPA_FLAG_COUNT:
        errors.append(f"CSV header has {len(flags)} flag columns after '{TPA_HEADER_ANCHOR}', expected {TPA_FLAG_COUNT}")
    alias_flags = [str(r.get("source_flag")) for r in _list(docs, "aliases.yaml", "tpa_flags", []) if isinstance(r, dict)]
    if alias_flags != flags:
        missing = [f for f in flags if f not in alias_flags]
        extra = [f for f in alias_flags if f not in flags]
        errors.append(
            f"aliases TPA flags do not match CSV header exactly (missing {missing}, extra {extra}, "
            f"order_equal={alias_flags == flags})"
        )
    return errors, []


def check_questions(docs: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    obs = {o["code"]: o for o in _list(docs, "observations.yaml", "observations", []) if isinstance(o, dict) and "code" in o}
    statuses = set(docs.get("observations.yaml", {}).get("statuses", []))
    ids: list[str] = []
    for q in _list(docs, "questions.yaml", "questions", errors):
        if not isinstance(q, dict):
            errors.append("questions.yaml: entry is not a mapping")
            continue
        qid = q.get("id")
        label = f"question {qid!r}"
        if not isinstance(qid, str) or not QUESTION_ID_RE.match(qid):
            errors.append(f"question id must match Q_ pattern: {qid!r}")
            continue
        ids.append(qid)
        ref = q.get("observation")
        if ref not in obs:
            errors.append(f"{label}: references unknown observation {ref!r}")
        prompt = q.get("prompt") or {}
        for lang in ("en", "ta", "tanglish"):
            if lang not in prompt:
                errors.append(f"{label}: prompt.{lang} key is required")
        options = q.get("options")
        if not isinstance(options, list) or not options:
            errors.append(f"{label}: options must be a non-empty list")
            continue
        vtype = obs.get(ref, {}).get("value_type")
        allowed_values = obs.get(ref, {}).get("allowed_values") or []
        for opt in options:
            if not isinstance(opt, dict):
                errors.append(f"{label}: option is not a mapping")
                continue
            value = opt.get("value")
            if vtype == "boolean" and value not in (True, False, None):
                errors.append(f"{label}: boolean option value must be true, false or null")
            if vtype == "enum" and value is not None and value not in allowed_values:
                errors.append(f"{label}: option value {value!r} not in observation allowed_values")
            if opt.get("status") not in statuses:
                errors.append(f"{label}: option status {opt.get('status')!r} not in vocabulary statuses")
            opt_label = opt.get("label") or {}
            for lang in ("en", "ta", "tanglish"):
                if lang not in opt_label:
                    errors.append(f"{label}: option label.{lang} key is required")
    errors += _dup_check("question id", ids)
    return errors


def check_critical_have_questions(docs: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    asked = {q.get("observation") for q in _list(docs, "questions.yaml", "questions", []) if isinstance(q, dict)}
    for entry in _list(docs, "observations.yaml", "observations", []):
        if isinstance(entry, dict) and entry.get("critical") is True and entry.get("code") not in asked:
            errors.append(f"critical observation {entry.get('code')!r} has no question")
    return errors


def check_rules(docs: dict[str, Any], services_py: Path = SERVICES_PY) -> list[str]:
    errors: list[str] = []
    version = docs.get("rules.yaml", {}).get("version") or {}
    rules_version = version.get("rules_version")
    if not isinstance(rules_version, str) or not re.match(r"^\d+\.\d+-draft-\d{3}$", rules_version):
        errors.append(f"rules.yaml: rules_version has unexpected format: {rules_version!r}")
    if version.get("status") != "demo_only":
        errors.append("rules.yaml: version.status must be demo_only")
    if not str(version.get("clinical_review", "")).strip():
        errors.append("rules.yaml: version.clinical_review is required")
    if version.get("statement") != "NOT CLINICAL":
        errors.append("rules.yaml: version.statement must be 'NOT CLINICAL'")
    if services_py.is_file():
        match = re.search(r'^MOCK_RULES_VERSION\s*=\s*"([^"]+)"', services_py.read_text(encoding="utf-8"), re.MULTILINE)
        if match is None:
            errors.append("core_v2/mocks/services.py: MOCK_RULES_VERSION not found")
        elif match.group(1) != rules_version:
            errors.append(f"rules_version {rules_version!r} != MOCK_RULES_VERSION {match.group(1)!r}")
    obs = observation_codes(docs)
    caps = capability_codes(docs)
    qids = question_ids(docs)
    rule_ids: list[str] = []
    for rule in _list(docs, "rules.yaml", "rules", errors):
        if not isinstance(rule, dict):
            errors.append("rules.yaml: rule entry is not a mapping")
            continue
        rid = rule.get("rule_id")
        if not isinstance(rid, str) or not RULE_ID_RE.match(rid):
            errors.append(f"rule_id does not match pattern: {rid!r}")
        rule_ids.append(str(rid))
        for code in rule.get("inputs", []):
            if code not in obs:
                errors.append(f"rule {rid}: input {code!r} is not an observation")
        if rule.get("status") != "demo_only":
            errors.append(f"rule {rid}: status must be demo_only")
        for outcome in rule.get("outcomes", []):
            for cap in outcome.get("required_capabilities", []):
                if cap not in caps:
                    errors.append(f"rule {rid}: required capability {cap!r} not in catalog")
            for code in outcome.get("missing_observation_codes", []):
                if code not in obs:
                    errors.append(f"rule {rid}: missing observation {code!r} not in vocabulary")
            nxt = outcome.get("next_question_id")
            if nxt is not None and nxt not in qids:
                errors.append(f"rule {rid}: next_question_id {nxt!r} not in question bank")
    errors += _dup_check("rule_id", rule_ids)
    return errors


def check_status_against_schema(docs: dict[str, Any], domain_schema: Path = DOMAIN_SCHEMA) -> list[str]:
    """Warning only: the observation status set differs from the frozen wire schema."""
    try:
        schema = json.loads(domain_schema.read_text(encoding="utf-8"))
        wire = set(schema["$defs"]["observation"]["properties"]["status"]["enum"])
    except (OSError, KeyError, json.JSONDecodeError):
        return ["could not read observation status enum from domain.schema.json"]
    local = set(docs.get("observations.yaml", {}).get("statuses", []))
    if local != wire:
        message = (
            f"observation statuses {sorted(local)} differ from domain.schema.json {sorted(wire)} "
            f"(only in vocab: {sorted(local - wire)}, only in schema: {sorted(wire - local)}); "
            "reported to lead engineer"
        )
        return [message]
    return []


def count_summary(docs: dict[str, Any]) -> dict[str, Any]:
    caps = capability_entries(docs)
    by_cat: dict[str, int] = {}
    for c in caps:
        by_cat[str(c.get("category"))] = by_cat.get(str(c.get("category")), 0) + 1
    obs = _list(docs, "observations.yaml", "observations", []) if docs.get("observations.yaml") else []
    qs = _list(docs, "questions.yaml", "questions", []) if docs.get("questions.yaml") else []
    aliases = _list(docs, "aliases.yaml", "tpa_flags", []) if docs.get("aliases.yaml") else []
    return {
        "observations": len(obs),
        "observations_ta_draft": sum(1 for o in obs if o.get("ta_status") == "draft"),
        "observations_critical": sum(1 for o in obs if o.get("critical") is True),
        "capabilities": len(caps) - by_cat.get("specialty", 0),
        "capabilities_by_category": by_cat,
        "specialties": by_cat.get("specialty", 0),
        "tpa_flags_mapped": len(aliases),
        "tpa_flags_null_target": sum(1 for a in aliases if a.get("target") is None),
        "tpa_flags_confirm_abbreviation": sum(1 for a in aliases if a.get("confirm_abbreviation") is True),
        "facility_types_mapped": len(_list(docs, "aliases.yaml", "registry_facility_types", []) if docs.get("aliases.yaml") else []),
        "questions": len(qs),
        "questions_ta_draft": sum(1 for q in qs if q.get("prompt", {}).get("ta")),
        "questions_tanglish_draft": sum(1 for q in qs if q.get("prompt", {}).get("tanglish")),
        "rules": len(docs.get("rules.yaml", {}).get("rules", []) or []),
    }


def validate(config_dir: Path = CONFIG_DIR, csv_path: Path = CSV_PATH) -> Report:
    report = Report()
    docs, parse_errors = load_documents(config_dir)
    report.errors += parse_errors
    if parse_errors:
        return report
    report.errors += check_observations(docs)
    report.errors += check_capabilities(docs)
    report.errors += check_alias_targets(docs)
    report.errors += check_registry_types(docs)
    tpa_errors, skipped = check_tpa_flags(docs, csv_path)
    report.errors += tpa_errors
    report.skipped += skipped
    report.errors += check_questions(docs)
    report.errors += check_critical_have_questions(docs)
    report.errors += check_rules(docs)
    report.warnings += check_status_against_schema(docs)
    report.counts = count_summary(docs)
    report.counts["files_parsed"] = f"{len(docs)}/{len(FILES)}"
    return report


def print_summary(report: Report) -> None:
    c = report.counts
    print("validate_vocab: config/v2 (prototype vocabulary, MOCK, NOT CLINICAL)")
    if c:
        print(f"  files parsed:        {c['files_parsed']}")
        print(f"  observations:        {c['observations']} (ta draft {c['observations_ta_draft']}, critical {c['observations_critical']})")
        cats = ", ".join(f"{k} {v}" for k, v in sorted(c["capabilities_by_category"].items()) if k != "specialty")
        print(f"  capabilities:        {c['capabilities']} ({cats})")
        print(f"  specialties:         {c['specialties']}")
        print(f"  TPA flags mapped:    {c['tpa_flags_mapped']} (null target {c['tpa_flags_null_target']}, confirm abbreviation {c['tpa_flags_confirm_abbreviation']})")
        print(f"  facility types:      {c['facility_types_mapped']} registry rows mapped")
        print(f"  questions:           {c['questions']} (ta draft {c['questions_ta_draft']}, tanglish draft {c['questions_tanglish_draft']})")
        print(f"  rules:               {c['rules']}")
    for msg in report.skipped:
        print(f"  SKIP: {msg}")
    for msg in report.warnings:
        print(f"  WARNING: {msg}")
    for msg in report.errors:
        print(f"  ERROR: {msg}")
    print(f"RESULT: {'FAIL' if report.errors else 'OK'} ({len(report.errors)} errors, {len(report.warnings)} warnings, {len(report.skipped)} skipped)")


def main() -> int:
    report = validate()
    print_summary(report)
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
