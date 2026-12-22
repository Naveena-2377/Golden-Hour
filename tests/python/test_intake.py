"""Bystander intake: the model's output is checked against config/v2/intake_plan.json before anything is used."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from core_v2 import intake
from core_v2.errors import ProviderUnavailable
from core_v2.providers.llm import InvalidModelOutput


@pytest.fixture(autouse=True)
def _llm_env(monkeypatch):
    monkeypatch.setenv("ENABLE_REAL_LLM", "true")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("ANTHROPIC_MODEL", "test-model")


def _turn(**over):
    base = {"understood": "A bystander reports one person", "reply": "Is the person awake?", "extracted": [], "signs": [], "next_question": "awake",
            "options": ["hacked"], "urgent_108": False, "ready_for_hospitals": False}
    base.update(over)
    return base


def test_unknown_ids_values_and_tiles_are_dropped():
    out = intake.validate_turn(_turn(
        extracted=[{"id": "casualties", "value": "two", "from_text": "two people"},
                   {"id": "casualties", "value": "fifty", "from_text": "x"},
                   {"id": "name", "value": "Ravi", "from_text": "my name is Ravi"},
                   {"id": "signs", "value": "T01", "from_text": "bleeding"}],
        signs=["T01", "T99"]))
    assert out["extracted"] == [{"id": "casualties", "value": "two", "from_text": "two people"}]
    assert out["signs"] == ["T01"]
    assert out["dropped"] == 4


def test_next_question_options_come_from_the_plan_not_the_model():
    out = intake.validate_turn(_turn())
    assert out["next_question"] == "awake"
    assert out["options"] == ["yes", "no", "unsure"]


def test_unknown_next_question_is_removed():
    out = intake.validate_turn(_turn(next_question="ask_for_name"))
    assert out["next_question"] is None and out["options"] == []


def test_missing_fields_are_rejected():
    with pytest.raises(InvalidModelOutput):
        intake.validate_turn({"reply": "hi"})


def test_free_text_question_accepts_any_text():
    out = intake.validate_turn(_turn(extracted=[{"id": "poison_detail", "value": "paracetamol at 10 am", "from_text": "x"}]))
    assert out["extracted"][0]["value"] == "paracetamol at 10 am"


def test_system_prompt_lists_tiles_and_questions_and_no_personal_fields():
    prompt = intake.system_prompt()
    assert "T04" in prompt and "head_impact" in prompt and "{{" not in prompt
    assert "Never ask for name, age" in prompt


def test_tool_schema_only_allows_plan_ids():
    schema = intake.tool_schema()["input_schema"]
    ids = schema["properties"]["extracted"]["items"]["properties"]["id"]["enum"]
    assert "casualties" in ids and "head_impact" in ids and "name" not in ids


def test_run_turn_uses_forced_tool_and_validates_output():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        seen["headers"] = request.headers
        tool_input = _turn(extracted=[{"id": "awake", "value": "no", "from_text": "not responding"}],
                           signs=["T03"], next_question="breathing", urgent_108=True)
        return httpx.Response(200, json={"content": [{"type": "tool_use", "name": "record_intake_turn", "input": tool_input}]})

    transport = httpx.MockTransport(handler)
    out = asyncio.run(intake.run_turn(transcript="he is not responding", language="en", known={},
                                      history=[], transport=transport))
    assert seen["body"]["tool_choice"] == {"type": "tool", "name": "record_intake_turn"}
    assert seen["headers"]["x-api-key"] == "test-key"
    assert out["urgent_108"] is True and out["signs"] == ["T03"]
    assert out["next_question"] == "breathing" and out["options"] == ["yes", "no", "unsure"]


def test_run_turn_refuses_when_llm_flag_is_off(monkeypatch):
    monkeypatch.setenv("ENABLE_REAL_LLM", "false")
    with pytest.raises(ProviderUnavailable):
        asyncio.run(intake.run_turn(transcript="x", language="en", known={}, history=[]))


def test_run_turn_rejects_model_output_without_the_tool_call():
    transport = httpx.MockTransport(lambda r: httpx.Response(200, json={"content": [{"type": "text", "text": "hello"}]}))
    with pytest.raises(InvalidModelOutput):
        asyncio.run(intake.run_turn(transcript="x", language="en", known={}, history=[], transport=transport))


def test_reply_keeps_one_question_only():
    assert intake.one_question("Evlo per? Breathing normal-aa irukkaa?") == "Breathing normal-aa irukkaa?"
    assert intake.one_question("Avar moochu vaangudhaa illaya. Evlo per kaayam?") == "Avar moochu vaangudhaa illaya. Evlo per kaayam?"
    assert intake.one_question("108-ku ippo call pannunga. Awake-a irukkaara?") == "108-ku ippo call pannunga. Awake-a irukkaara?"


def test_tanglish_question_uses_reviewed_plan_wording():
    from core_v2.intake import approved_reply
    out = {"reply": "Evlo per?", "next_question": "casualties", "options": ["one", "two", "three_plus", "unsure"]}
    assert approved_reply(out, "tanglish")["reply"] == "Evlo per kaayam pattirukkanga?"
    # The voice speaks what the screen shows: no separate spoken text for Tanglish.
    live = {**out, "spoken_ta": "எத்தனை பேர் காயம்?"}
    assert approved_reply(live, "tanglish")["spoken_ta"] is None
    assert approved_reply(live, "tanglish")["reply"] == "Evlo per kaayam pattirukkanga?"
    assert approved_reply(out, "ta")["reply"] == "எத்தனை பேருக்கு காயம்?"
    assert approved_reply(out, "en")["reply"] == "Evlo per?"
    no_question = {"reply": "Sariyaa puriyala.", "next_question": None, "options": []}
    assert approved_reply(no_question, "tanglish")["reply"] == "Sariyaa puriyala."


def test_tanglish_reply_is_spoken_as_shown_not_in_tamil_script():
    from core_v2.intake import approved_reply
    free = {"reply": "Sariyaa puriyala.", "spoken_ta": "சரியா புரியல.", "next_question": None, "options": []}
    out = approved_reply(free, "tanglish")
    assert out["reply"] == "Sariyaa puriyala." and out["spoken_ta"] is None
    asked = {"reply": "Evlo per?", "spoken_ta": None, "next_question": "casualties", "options": ["one"]}
    out = approved_reply(asked, "tanglish")
    assert out["reply"] == "Evlo per kaayam pattirukkanga?" and out["spoken_ta"] is None
    tamil = approved_reply(asked, "ta")
    assert tamil["reply"] == "எத்தனை பேருக்கு காயம்?" and tamil["spoken_ta"] is None
    assert approved_reply(free, "en")["spoken_ta"] is None
    assert approved_reply(free, "ta")["spoken_ta"] is None
