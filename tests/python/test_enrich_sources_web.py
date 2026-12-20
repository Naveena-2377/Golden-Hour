"""Verification rules for hospital capability evidence from sources. Synthetic fixtures only."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def esw():
    spec = importlib.util.spec_from_file_location(
        "enrich_sources_web", ROOT / "scripts" / "v2" / "enrich_sources_web.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


VOCAB = {"cardiology": "specialty", "neurosurgery": "specialty", "trauma_care": "emergency"}
ALIASES = [("cardiology", "cardiology", False), ("neurosurgery", "neurosurgery", False),
           ("ofms", "oral_maxillofacial_surgery", True)]

TPA_TEXT = (
    "s_no,tpa,entity_code,hospital_name,cardiology,neurosurgery\n"
    '1,MA,H_1,"Alpha Govt Hospital, Town",true,false\n'
    '2,MA,H_2,Beta Clinic,false,true\n'
    "3,MA,H_3,Gamma Imaging Centre,true,true\n"
)


def _tpa_rows():
    import csv
    import io

    return list(csv.DictReader(io.StringIO(TPA_TEXT)))


def _dir(hid, name, code, review="false", raw_name=None):
    return {
        "hospital_id": hid,
        "hospital_name": name,
        "district": "Alpha",
        "ownership": "government",
        "nk48_level": "2",
        "taei_level": "",
        "cmchis_entity_code": code,
        "cmchis_name_raw": raw_name if raw_name is not None else name,
        "identity_review_required": review,
        "scheme_cardiology": "listed",
        "scheme_neurosurgery": "listed",
    }


def test_absence_in_source_writes_no_row(esw):
    directory = [_dir("T-1", "Alpha Govt Hospital, Town", "H_1")]
    rows, _, status = esw.build_cmchis_rows(directory, _tpa_rows(), TPA_TEXT, VOCAB, ALIASES)
    # H_1 has cardiology true and neurosurgery false: only cardiology may be written.
    assert [r["capability_code"] for r in rows] == ["cardiology"]
    assert status["T-1"] == "entity_code_and_exact_name"


def test_directory_not_listed_writes_no_row_even_if_source_true(esw):
    d = _dir("T-2", "Beta Clinic", "H_2")
    d["scheme_neurosurgery"] = "not_listed"
    d["scheme_cardiology"] = "not_listed"
    rows, _, _ = esw.build_cmchis_rows([d], _tpa_rows(), TPA_TEXT, VOCAB, ALIASES)
    assert rows == []


def test_identity_required_name_mismatch_and_review_flag(esw):
    mismatch = _dir("T-3", "Beta Clinic", "H_2", raw_name="Different Name")
    review = _dir("T-4", "Beta Clinic", "H_2", review="true")
    rows, counters, status = esw.build_cmchis_rows(
        [mismatch, review], _tpa_rows(), TPA_TEXT, VOCAB, ALIASES
    )
    assert rows == []
    assert status["T-3"] == "name_mismatch"
    assert status["T-4"] == "identity_review_required"


def test_missing_entity_code_is_not_matched(esw):
    rows, _, status = esw.build_cmchis_rows(
        [_dir("T-5", "Alpha Govt Hospital, Town", "")], _tpa_rows(), TPA_TEXT, VOCAB, ALIASES
    )
    assert rows == [] and status["T-5"] == "no_entity_code"


def test_imaging_centre_name_is_excluded(esw):
    d = _dir("T-6", "Gamma Imaging Centre", "H_3")
    rows, _, status = esw.build_cmchis_rows([d], _tpa_rows(), TPA_TEXT, VOCAB, ALIASES)
    assert rows == [] and status["T-6"] == "non_hospital_name"


def test_quote_is_verbatim_source_text(esw):
    quote = esw.cmchis_record_quote(TPA_TEXT, "H_1", "Alpha Govt Hospital, Town")
    assert quote == 'H_1,"Alpha Govt Hospital, Town"'
    assert quote in TPA_TEXT


def test_quote_missing_when_code_not_unique(esw):
    assert esw.cmchis_record_quote(TPA_TEXT + "9,MA,H_1,X,true,true\n", "H_1", "X") is None


def test_no_sibling_inference(esw):
    directory = [_dir("T-1", "Alpha Govt Hospital, Town", "H_1"), _dir("T-7", "Unlisted Sibling", "")]
    rows, _, _ = esw.build_cmchis_rows(directory, _tpa_rows(), TPA_TEXT, VOCAB, ALIASES)
    assert {r["hospital_id"] for r in rows} == {"T-1"}


def test_confirm_abbreviation_flags_are_skipped(esw):
    d = _dir("T-1", "Alpha Govt Hospital, Town", "H_1")
    d["scheme_ofms"] = "listed"
    rows, _, _ = esw.build_cmchis_rows([d], _tpa_rows(), TPA_TEXT, VOCAB, ALIASES)
    assert all(r["capability_code"] != "oral_maxillofacial_surgery" for r in rows)


def test_non_specialty_target_is_skipped(esw):
    aliases = [("trauma_care", "trauma_care", False)]
    d = _dir("T-1", "Alpha Govt Hospital, Town", "H_1")
    d["scheme_trauma_care"] = "listed"
    rows, counters, _ = esw.build_cmchis_rows([d], _tpa_rows(), TPA_TEXT, VOCAB, aliases)
    assert rows == [] and counters.get("target_not_specialty_skipped", 0) >= 1


@pytest.fixture
def web_env(esw, tmp_path, monkeypatch):
    raw = tmp_path / "web"
    raw.mkdir()
    (raw / "snap.txt").write_text("Department of Cardiology runs a 24 hour cath lab service.\n", encoding="utf-8")
    inp = tmp_path / "web_evidence_input.json"
    monkeypatch.setattr(esw, "WEB_RAW", raw)
    monkeypatch.setattr(esw, "WEB_INPUT", inp)
    return esw, inp


def _write_input(inp: Path, rows, checked_ok=True, quote_source=True):
    data = {
        "sources": [
            {
                "source_id": "WEB_TEST_SOURCE",
                "url": "https://example.gov.in/dept",
                "retrieved_on": "2026-12-20",
                "snapshot_file": "snap.txt",
                "licence_status": "UNKNOWN",
                "robots_checked": checked_ok,
                "terms_checked": True,
            }
        ],
        "rows": rows,
        "checked": [{"hospital_id": "T-1", "source_id": "WEB_TEST_SOURCE"}],
    }
    inp.write_text(json.dumps(data), encoding="utf-8")


def _row(**kw):
    base = {
        "hospital_id": "T-1",
        "capability_code": "cardiology",
        "source_id": "WEB_TEST_SOURCE",
        "quote": "Department of Cardiology runs a 24 hour cath lab service.",
        "identity_basis": "official_site_hospital_name_match",
        "identity_confidence": "high",
        "value": "documented_in_source",
    }
    base.update(kw)
    return base


def test_web_row_accepted_with_verbatim_quote(web_env):
    esw, inp = web_env
    _write_input(inp, [_row()])
    rows, _, stats = esw.load_web_input(inp, {"T-1"}, VOCAB)
    assert len(rows) == 1 and rows[0]["status"] == "web_documented"


@pytest.mark.parametrize(
    "override,reason",
    [
        ({"quote": ""}, "quote_missing"),
        ({"quote": "Cardiology is available 24 hours at every site."}, "quote_not_in_snapshot"),
        ({"identity_confidence": "medium"}, "identity_not_high_confidence"),
        ({"value": "not_documented"}, "value_not_documented_in_source"),
        ({"value": "absent"}, "value_not_documented_in_source"),
        ({"capability_code": "not_a_code"}, "capability_not_in_vocabulary"),
        ({"hospital_id": "T-404"}, "hospital_not_in_directory"),
    ],
)
def test_web_row_rejections(web_env, override, reason):
    esw, inp = web_env
    _write_input(inp, [_row(**override)])
    rows, _, stats = esw.load_web_input(inp, {"T-1"}, VOCAB)
    assert rows == []
    assert stats["rejected"].get(reason, 0) == 1


def test_web_source_without_robots_and_terms_check_is_unusable(web_env):
    esw, inp = web_env
    _write_input(inp, [_row()], checked_ok=False)
    rows, registry, stats = esw.load_web_input(inp, {"T-1"}, VOCAB)
    assert rows == [] and registry == []
    assert stats["rejected"]["source_without_robots_and_terms_check"] == 1


def test_web_input_absent_writes_nothing(esw, tmp_path, monkeypatch):
    monkeypatch.setattr(esw, "WEB_INPUT", tmp_path / "missing.json")
    rows, registry, stats = esw.load_web_input(tmp_path / "missing.json", set(), VOCAB)
    assert rows == [] and registry == [] and stats["input_present"] is False


def test_html_entity_in_snapshot_matches_decoded_quote(web_env, tmp_path):
    """Official Tamil Nadu pages encode '&' as '&amp;'. The quote in the rule is the visible text."""
    esw, inp = web_env
    (esw.WEB_RAW / "snap.html").write_text(
        "<html><body><table><tr><td>Trauma Care &amp; Emergency Ward</td><td>12</td></tr></table></body></html>",
        encoding="utf-8",
    )
    data = {
        "sources": [{
            "source_id": "WEB_TEST_SOURCE", "url": "https://example.nic.in/health/", "retrieved_on": "2026-12-20",
            "snapshot_file": "snap.html", "licence_status": "UNKNOWN", "robots_checked": True, "terms_checked": True,
        }],
        "rows": [_row(capability_code="trauma_care", quote="Trauma Care & Emergency Ward")],
        "checked": [{"hospital_id": "T-1", "source_id": "WEB_TEST_SOURCE"}],
    }
    inp.write_text(json.dumps(data), encoding="utf-8")
    rows, _, stats = esw.load_web_input(inp, {"T-1"}, VOCAB | {"trauma_care": "emergency"})
    assert len(rows) == 1 and rows[0]["capability_code"] == "trauma_care"
    assert stats["rejected"] == {}
