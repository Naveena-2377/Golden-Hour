"""First-aid card selection tests. Owner: M2.

No network. The model is faked, or the Anthropic adapter is exercised through httpx.MockTransport.
Passage text is not tracked. It lives in the git-ignored local file
data/statewide/raw/downloads-2026-12-20/guidance/first_aid_cards.local.yaml. Tests that need passage text, or a
selected card, skip with a reason when that file is absent, so a clean checkout still runs. Tests of the
not_configured state run in both cases.
"""
from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import re

import httpx
import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.v2.first_aid as first_aid_module
from api.v2 import install
from api.v2.config import V2Settings
from api.v2.first_aid import (
    CARDS_PATH,
    EXPECTED_LABEL,
    LOCAL_CARDS_PATH,
    NOT_LICENSED_REASON,
    REPO_ROOT,
    CardSchemaError,
    FirstAidRequest,
    load_cards,
    select_first_aid,
    validate_card_file,
)
from api.v2.routes.guidance import get_first_aid_selector
from core_v2.errors import ProviderUnavailable
from core_v2.providers.llm import ANTHROPIC_URL, AnthropicLLMExtractor, InvalidModelOutput

CARDS_TRACKED = load_cards(local_path=REPO_ROOT / "does-not-exist.yaml")  # metadata only, no passage text
LOCAL_PRESENT = LOCAL_CARDS_PATH.exists()
CARDS = load_cards() if LOCAL_PRESENT else CARDS_TRACKED
LABEL_TEXT = "Published first-aid guidance. Not clinically approved for this app. Follow the instructions of the 108 operator or the ambulance team first."
ENGLISH_IDS = tuple(c["card_id"] for c in CARDS["cards"] if c["language"] == "en")
NEEDS_LOCAL = pytest.mark.skipif(
    not LOCAL_PRESENT,
    reason=f"local first-aid passage file absent ({LOCAL_CARDS_PATH.name}); passage text is not licensed for distribution",
)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


class FakeSelector:
    """Returns a scripted choice and records calls. It never produces instruction text."""

    def __init__(self, choice: str | Exception):
        self.choice = choice
        self.calls: list[dict] = []

    async def select_first_aid_card(self, *, report, language, card_ids):
        self.calls.append({"report": report, "language": language, "card_ids": card_ids})
        if isinstance(self.choice, Exception):
            raise self.choice
        return self.choice


@pytest.fixture
def real_llm_on(monkeypatch):
    monkeypatch.setenv("ENABLE_REAL_LLM", "true")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    monkeypatch.setenv("ANTHROPIC_MODEL", "test-model")


def _run(request: FirstAidRequest, selector) -> dict:
    return asyncio.run(select_first_aid(request, selector=selector))


@pytest.fixture
def local_absent(monkeypatch, tmp_path):
    """Point the loader at a path that does not exist, as on a clean checkout."""
    monkeypatch.setattr(first_aid_module, "LOCAL_CARDS_PATH", tmp_path / "missing.local.yaml")


# ---- card file schema --------------------------------------------------------------------------

def test_card_file_matches_schema():
    data = yaml.safe_load(CARDS_PATH.read_text(encoding="utf-8"))
    assert validate_card_file(data) is data
    assert data["label"] == LABEL_TEXT == EXPECTED_LABEL
    assert len(data["cards"]) == 10


def test_tracked_card_file_holds_no_passage_text():
    raw = CARDS_PATH.read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    assert all("passages" not in card for card in data["cards"])
    assert sum(len(card["passage_sha256"]) for card in data["cards"]) == 34


def test_schema_rejects_bad_files():
    base = yaml.safe_load(CARDS_PATH.read_text(encoding="utf-8"))

    bad_scenario = copy.deepcopy(base)
    bad_scenario["cards"][0]["scenario"] = "made_up"
    with pytest.raises(CardSchemaError):
        validate_card_file(bad_scenario)

    bad_label = copy.deepcopy(base)
    bad_label["label"] = "Approved by a doctor."
    with pytest.raises(CardSchemaError):
        validate_card_file(bad_label)

    no_source = copy.deepcopy(base)
    no_source["cards"][0]["source_id"] = "unknown_source"
    with pytest.raises(CardSchemaError):
        validate_card_file(no_source)

    bad_sha = copy.deepcopy(base)
    bad_sha["sources"][0]["snapshot_pdf_sha256"] = "not-a-hash"
    with pytest.raises(CardSchemaError):
        validate_card_file(bad_sha)


def test_every_card_has_a_source_and_an_english_or_tamil_language():
    sources = {s["source_id"]: s for s in CARDS["sources"]}
    for card in CARDS["cards"]:
        assert card["source_id"] in sources
        assert card["language"] in {"en", "ta"}
        assert card["passage_sha256"]


def test_local_passages_must_match_tracked_hashes(tmp_path):
    local = yaml.safe_load(LOCAL_CARDS_PATH.read_text(encoding="utf-8")) if LOCAL_PRESENT else None
    if local is None:
        pytest.skip(f"local first-aid passage file absent ({LOCAL_CARDS_PATH.name})")
    tampered = copy.deepcopy(local)
    tampered["cards"][0]["passages"][0] += " "
    path = tmp_path / "tampered.local.yaml"
    path.write_text(yaml.safe_dump(tampered, allow_unicode=True, sort_keys=False), encoding="utf-8")
    with pytest.raises(CardSchemaError):
        load_cards(local_path=path)


def test_absent_local_file_loads_metadata_only(tmp_path):
    data = load_cards(local_path=tmp_path / "missing.local.yaml")
    assert data["local_content"] == "absent"
    assert all(card["passages"] is None for card in data["cards"])


# ---- passages are verbatim in the snapshot ---------------------------------------------------

def _snapshot_text(source: dict) -> str:
    path = REPO_ROOT / source["snapshot_text"]
    if not path.exists():
        pytest.skip(f"snapshot absent ({source['snapshot_text']}); run the download step to verify passages")
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == source["snapshot_text_sha256"], "text snapshot changed"
    return _norm(raw.decode("utf-8"))


@pytest.mark.parametrize("card", CARDS["cards"], ids=lambda c: c["card_id"])
@NEEDS_LOCAL
def test_every_passage_is_a_verbatim_substring_of_the_snapshot(card):
    source = next(s for s in CARDS["sources"] if s["source_id"] == card["source_id"])
    text = _snapshot_text(source)
    for passage in card["passages"]:
        assert _norm(passage) in text, f"{card['card_id']}: passage not found verbatim: {passage[:80]}"


def test_pdf_snapshot_hash_matches_when_present():
    for source in CARDS["sources"]:
        path = REPO_ROOT / source["snapshot_pdf"]
        if not path.exists():
            pytest.skip(f"PDF snapshot absent ({source['snapshot_pdf']})")
        assert hashlib.sha256(path.read_bytes()).hexdigest() == source["snapshot_pdf_sha256"]


# ---- selection ----------------------------------------------------------------------------------

def test_flag_false_is_not_configured_and_never_calls_the_model(monkeypatch):
    monkeypatch.delenv("ENABLE_REAL_LLM", raising=False)
    selector = FakeSelector("fa_burns")
    result = _run(FirstAidRequest(report="my hand is burned", language="en"), selector)
    assert result["state"] == "not_configured"
    assert result["card"] is None
    assert selector.calls == []


@NEEDS_LOCAL
def test_selects_a_card_and_returns_its_sourced_text(real_llm_on):
    selector = FakeSelector("fa_burns")
    result = _run(FirstAidRequest(report="hot oil on my arm", language="en"), selector)
    assert result["state"] == "selected"
    card = result["card"]
    expected = next(c for c in CARDS["cards"] if c["card_id"] == "fa_burns")
    assert card["passages"] == expected["passages"]
    assert card["source"]["url"].startswith("https://")
    assert card["source"]["retrieved_on"] == "2026-12-20"
    assert len(card["source"]["snapshot_sha256"]) == 64
    assert selector.calls[0]["card_ids"] == ENGLISH_IDS


@NEEDS_LOCAL
def test_model_selection_outside_closed_list_is_an_error(real_llm_on):
    result = _run(FirstAidRequest(report="snake bite", language="en"), FakeSelector("fa_snake_bite_invented"))
    assert result["state"] == "error"
    assert result["reason"] == "invalid_model_output"
    assert result["card"] is None


@NEEDS_LOCAL
def test_no_match_is_unavailable_not_a_stand_in(real_llm_on):
    result = _run(FirstAidRequest(report="I feel a bit unsure what is happening", language="en"),
                  FakeSelector("none"))
    assert result["state"] == "unavailable"
    assert result["reason"] == "no_matching_card"
    assert result["card"] is None


@NEEDS_LOCAL
def test_model_unavailable_is_unavailable(real_llm_on):
    result = _run(FirstAidRequest(report="burn", language="en"),
                  FakeSelector(ProviderUnavailable("down", details={"reason": "http_status", "status": 500})))
    assert result["state"] == "unavailable"
    assert result["reason"] == "model_unavailable"


@NEEDS_LOCAL
def test_invalid_model_output_from_adapter_is_error(real_llm_on):
    result = _run(FirstAidRequest(report="burn", language="en"),
                  FakeSelector(InvalidModelOutput("card_id_outside_closed_list")))
    assert result["state"] == "error"
    assert result["reason"] == "invalid_model_output"


@NEEDS_LOCAL
def test_tamil_has_no_sourced_card_and_says_so(real_llm_on):
    selector = FakeSelector("fa_burns")
    for language in ("ta", "tanglish"):
        result = _run(FirstAidRequest(report="தீக்காயம்", language=language), selector)
        assert result["state"] == "unavailable"
        assert result["message"] == "Tamil guidance not available from a sourced document"
        assert result["card"] is None
    assert selector.calls == [], "the model must not run for a language with no sourced card"


@NEEDS_LOCAL
def test_every_response_state_carries_the_label_and_the_emergency_number(monkeypatch):
    monkeypatch.delenv("ENABLE_REAL_LLM", raising=False)
    samples = [_run(FirstAidRequest(report="x", language="en"), FakeSelector("fa_burns"))]
    monkeypatch.setenv("ENABLE_REAL_LLM", "true")
    samples.append(_run(FirstAidRequest(report="x", language="en"), FakeSelector("none")))
    samples.append(_run(FirstAidRequest(report="x", language="en"), FakeSelector("fa_bogus")))
    samples.append(_run(FirstAidRequest(report="x", language="en"), FakeSelector("fa_burns")))
    states = {s["state"] for s in samples}
    assert states == {"not_configured", "unavailable", "error", "selected"}
    for result in samples:
        assert result["label"] == LABEL_TEXT
        assert result["emergency_call"] == {"number": "108", "mode": "simulation"}


# ---- adapter: the model output is checked strictly -----------------------------------------------

def _adapter_response(tool_input) -> httpx.Response:
    return httpx.Response(200, json={
        "stop_reason": "tool_use",
        "content": [{"type": "tool_use", "name": "select_first_aid_card", "input": tool_input}],
    })


def _run_adapter(transport, report="burn on my hand"):
    extractor = AnthropicLLMExtractor(transport=transport)
    return asyncio.run(extractor.select_first_aid_card(report=report, language="en", card_ids=ENGLISH_IDS))


def test_adapter_sends_the_closed_list_and_returns_a_valid_id(real_llm_on):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return _adapter_response({"card_id": "fa_burns"})

    assert _run_adapter(httpx.MockTransport(handler)) == "fa_burns"
    assert seen["url"] == ANTHROPIC_URL
    enum = seen["body"]["tools"][0]["input_schema"]["properties"]["card_id"]["enum"]
    assert set(enum) == set(ENGLISH_IDS) | {"none"}
    assert seen["body"]["tool_choice"] == {"type": "tool", "name": "select_first_aid_card"}


@pytest.mark.parametrize("tool_input", [
    {"card_id": "fa_invented"},
    {"card_id": "fa_burns", "text": "Put butter on it."},
    {"instructions": "free text"},
    {"card_id": 7},
])
def test_adapter_rejects_out_of_list_or_extra_fields(real_llm_on, tool_input):
    with pytest.raises(InvalidModelOutput):
        _run_adapter(httpx.MockTransport(lambda request: _adapter_response(tool_input)))


# ---- HTTP: POST /v2/guidance -------------------------------------------------------------------

def _client(selector=None) -> TestClient:
    app = FastAPI()
    install(app, V2Settings())
    if selector is not None:
        app.dependency_overrides[get_first_aid_selector] = lambda: selector
    return TestClient(app)


@NEEDS_LOCAL
def test_http_first_aid_request_selects_a_card(real_llm_on):
    response = _client(FakeSelector("fa_choking")).post("/v2/guidance",
                                                       json={"report": "he cannot breathe and is choking", "language": "en"})
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "selected"
    assert body["card"]["card_id"] == "fa_choking"
    assert body["label"] == LABEL_TEXT


def test_http_first_aid_flag_off_is_not_configured(monkeypatch):
    monkeypatch.delenv("ENABLE_REAL_LLM", raising=False)
    selector = FakeSelector("fa_choking")
    response = _client(selector).post("/v2/guidance", json={"report": "choking", "language": "en"})
    assert response.status_code == 200
    assert response.json()["state"] == "not_configured"
    assert selector.calls == []


def test_absent_local_file_returns_not_configured_with_the_licence_reason(real_llm_on, local_absent):
    selector = FakeSelector("fa_burns")
    result = _run(FirstAidRequest(report="hot oil on my arm", language="en"), selector)
    assert result["state"] == "not_configured"
    assert result["reason"] == NOT_LICENSED_REASON == (
        "first-aid text is not licensed for distribution in this build; local source content missing")
    assert result["card"] is None
    assert result["label"] == LABEL_TEXT
    assert result["emergency_call"] == {"number": "108", "mode": "simulation"}
    assert selector.calls == [], "the model must not run without licensed local text"


def test_absent_local_file_over_http_returns_not_configured(real_llm_on, local_absent):
    response = _client(FakeSelector("fa_choking")).post(
        "/v2/guidance", json={"report": "he is choking", "language": "en"})
    assert response.status_code == 200
    assert response.json()["state"] == "not_configured"
    assert response.json()["reason"] == NOT_LICENSED_REASON


def test_http_first_aid_rejects_unknown_fields(real_llm_on):
    response = _client(FakeSelector("fa_choking")).post(
        "/v2/guidance", json={"report": "choking", "language": "en", "extra": True})
    assert response.status_code == 422
