"""Bystander voice intake: one model turn (Golden Hour 2.0).

The model reads what the bystander said, records facts from the approved question list, records injury signs as
tile ids T01..T11, and asks at most one approved question. It never triages, never chooses a hospital, never decides
whether an ambulance is available, and never writes first-aid instructions. The rules engine does those things.

Output is forced through one tool call, and every field is checked against config/v2/intake_plan.json before it
leaves this module. Anything outside the approved ids, options or tiles is dropped and counted.

Logging policy: this module never logs the transcript, the answers or the reply.
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import httpx

from core_v2 import http_pool
from core_v2.errors import ProviderUnavailable, RequestTimeout
from core_v2.providers.base import ENABLE_REAL_LLM_ENV, PROVIDER_TIMEOUT_S, real_provider_enabled
from core_v2.providers.llm import ANTHROPIC_URL, ANTHROPIC_VERSION, InvalidModelOutput

ROOT = Path(__file__).resolve().parents[1]
PLAN_PATH = ROOT / "config" / "v2" / "intake_plan.json"
PROMPT_PATH = ROOT / "config" / "v2" / "intake_system_prompt.md"
TOOL_NAME = "record_intake_turn"
LANGUAGES = ("en", "ta", "tanglish")
MAX_TRANSCRIPT_CHARS = 8000   # about 5 minutes of spoken description
MAX_HISTORY_TURNS = 6
MAX_OUTPUT_TOKENS = 700
REPLY_MAX_CHARS = 300


@lru_cache(maxsize=1)
def load_plan() -> dict[str, Any]:
    return json.loads(PLAN_PATH.read_text(encoding="utf-8"))


def _all_questions(plan: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for section in ("engine_questions", "situation_questions", "logistics"):
        out.update(plan[section])
    return out


def allowed_options(plan: dict[str, Any] | None = None) -> dict[str, list[str]]:
    """Option values per question id. Free-text questions list only their non-text options."""
    plan = plan or load_plan()
    return {qid: list(q["options"]) for qid, q in _all_questions(plan).items()}


def tile_ids(plan: dict[str, Any] | None = None) -> list[str]:
    plan = plan or load_plan()
    return list(plan["tiles"].keys())


def system_prompt(plan: dict[str, Any] | None = None) -> str:
    plan = plan or load_plan()
    template = PROMPT_PATH.read_text(encoding="utf-8")
    tiles = "\n".join(f"- {tid}: {label}" for tid, label in plan["tiles"].items())
    questions = "\n".join(
        f"- {qid} ({q.get('text', '')}) options: {', '.join(q['options'])}"
        for qid, q in _all_questions(plan).items()
    )
    return (template
            .replace("{{TILE_LIST}}", tiles)
            .replace("{{QUESTION_LIST}}", questions)
            .replace("{{MAX_QUESTIONS}}", str(plan.get("max_questions", 6))))


def tool_schema(plan: dict[str, Any] | None = None) -> dict[str, Any]:
    plan = plan or load_plan()
    ids = list(_all_questions(plan).keys())
    return {
        "name": TOOL_NAME,
        "description": "Record facts from the bystander's message and name at most one next approved question.",
        "input_schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["understood", "reply", "extracted", "signs", "next_question", "options", "urgent_108", "ready_for_hospitals"],
            "properties": {
                "understood": {"type": "string", "maxLength": 400},
                "reply": {"type": "string", "maxLength": REPLY_MAX_CHARS},
                # Optional: the same reply in Tamil script, used only for speech when the language is Tanglish.
                "reply_ta": {"type": "string", "maxLength": REPLY_MAX_CHARS},
                "extracted": {
                    "type": "array", "maxItems": 20,
                    "items": {
                        "type": "object", "additionalProperties": False,
                        "required": ["id", "value", "from_text"],
                        "properties": {
                            "id": {"type": "string", "enum": ids},
                            "value": {"type": "string", "maxLength": 120},
                            "from_text": {"type": "string", "maxLength": 200},
                        },
                    },
                },
                "signs": {"type": "array", "uniqueItems": True, "items": {"type": "string", "enum": tile_ids(plan)}},
                "next_question": {"anyOf": [{"type": "string", "enum": ids}, {"type": "null"}]},
                "options": {"type": "array", "maxItems": 10, "items": {"type": "string", "maxLength": 40}},
                "urgent_108": {"type": "boolean"},
                "ready_for_hospitals": {"type": "boolean"},
            },
        },
    }


def one_question(reply: str) -> str:
    """The reply may state facts, but it asks at most one question. When it asks several, only the last one is kept."""
    parts = [p for p in re.split(r"(?<=[.!?])\s+", reply.strip()) if p]
    question_at = [i for i, p in enumerate(parts) if p.endswith("?")]
    if len(question_at) <= 1:
        return reply.strip()
    keep = set(range(len(parts))) - set(question_at) | {question_at[-1]}
    return " ".join(parts[i] for i in range(len(parts)) if i in keep)


def validate_turn(out: Any, plan: dict[str, Any] | None = None) -> dict[str, Any]:
    """Check the tool input against the plan. Unknown ids, values and tiles are dropped and counted, not trusted."""
    plan = plan or load_plan()
    if not isinstance(out, dict):
        raise InvalidModelOutput("not_object")
    for key in ("understood", "reply", "extracted", "signs", "next_question", "options", "urgent_108", "ready_for_hospitals"):
        if key not in out:
            raise InvalidModelOutput(f"missing_{key}")
    if not isinstance(out["reply"], str) or len(out["reply"]) > REPLY_MAX_CHARS:
        raise InvalidModelOutput("reply")
    if not isinstance(out["urgent_108"], bool) or not isinstance(out["ready_for_hospitals"], bool):
        raise InvalidModelOutput("flags")
    options = allowed_options(plan)
    dropped = 0

    extracted: list[dict[str, str]] = []
    if not isinstance(out["extracted"], list):
        raise InvalidModelOutput("extracted")
    for item in out["extracted"]:
        if not isinstance(item, dict):
            dropped += 1
            continue
        qid, value = item.get("id"), item.get("value")
        if qid not in options or not isinstance(value, str):
            dropped += 1
            continue
        if qid == "signs":
            dropped += 1  # signs are recorded through the "signs" field only
            continue
        free_text = qid == "poison_detail"
        if not free_text and value not in options[qid]:
            dropped += 1
            continue
        if free_text and not value.strip():
            dropped += 1
            continue
        extracted.append({"id": qid, "value": value[:120], "from_text": str(item.get("from_text", ""))[:200]})

    tiles = set(tile_ids(plan))
    signs_in = out["signs"] if isinstance(out["signs"], list) else []
    signs = sorted({s for s in signs_in if isinstance(s, str) and s in tiles})
    dropped += len(signs_in) - len(signs)

    next_q = out["next_question"]
    next_options: list[str] = []
    if next_q is not None:
        if not isinstance(next_q, str) or next_q not in options or next_q == "signs":
            dropped += 1
            next_q = None
        else:
            next_options = list(options[next_q])  # the server sets the options; the model cannot add its own

    return {
        "understood": str(out["understood"])[:400].strip(),
        "reply": one_question(out["reply"]),
        "spoken_ta": (out["reply_ta"].strip()[:REPLY_MAX_CHARS] or None) if isinstance(out.get("reply_ta"), str) else None,
        "extracted": extracted,
        "signs": signs,
        "next_question": next_q,
        "options": next_options,
        "urgent_108": out["urgent_108"],
        "ready_for_hospitals": out["ready_for_hospitals"],
        "dropped": dropped,
    }


def _history_block(history: list[dict[str, str]]) -> list[dict[str, str]]:
    clean = []
    for h in history[-MAX_HISTORY_TURNS:]:
        role = "bystander" if h.get("role") == "bystander" else "assistant"
        text = str(h.get("text", ""))[:MAX_TRANSCRIPT_CHARS]
        if text:
            clean.append({"role": role, "text": text})
    return clean


async def run_turn(*, transcript: str, language: str, known: dict[str, Any], history: list[dict[str, str]],
                   transport: httpx.AsyncBaseTransport | None = None, timeout_s: float = PROVIDER_TIMEOUT_S) -> dict[str, Any]:
    """One turn. A reply that fails schema validation (the model left out a required field, measured about 1 in 5 on a
    long message) is asked for once more. Nothing is guessed: the second failure is raised as before."""
    kwargs = {"transcript": transcript, "language": language, "known": known, "history": history, "transport": transport, "timeout_s": timeout_s}
    try:
        out = await _run_turn_once(**kwargs)
    except InvalidModelOutput:
        out = await _run_turn_once(**kwargs)
    return approved_reply(out, language)


def approved_reply(out: dict[str, Any], language: str, plan: dict[str, Any] | None = None) -> dict[str, Any]:
    """The voice speaks exactly what the screen shows, in the language selected. Approved questions use the reviewed wording
    from the plan (not the model's phrasing, which varied and was often improper). Tanglish is shown and spoken as romanised
    Tanglish; Tamil is shown and spoken in Tamil script; English as is. The model's Tamil-script reply is not spoken, because
    it varied between runs and could ask a different question from the one on screen."""
    qid = out.get("next_question")
    entry = _all_questions(plan or load_plan()).get(qid, {}) if qid else {}
    texts = entry.get("text_by_language") or {}
    if language == "tanglish":
        return {**out, "reply": texts.get("tanglish") or out["reply"], "spoken_ta": None}
    if language == "ta":
        return {**out, "reply": texts.get("ta") or out["reply"], "spoken_ta": None}
    return {**out, "spoken_ta": None}


async def _run_turn_once(*, transcript: str, language: str, known: dict[str, Any], history: list[dict[str, str]],
                         transport: httpx.AsyncBaseTransport | None = None, timeout_s: float = PROVIDER_TIMEOUT_S) -> dict[str, Any]:
    if not real_provider_enabled(ENABLE_REAL_LLM_ENV):
        raise ProviderUnavailable("intake model is not_configured: ENABLE_REAL_LLM is false",
                                  details={"reason": "provider_disabled"})
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    model = os.environ.get("ANTHROPIC_MODEL", "")
    if not key or not model:
        raise ProviderUnavailable("Anthropic is not configured (key or model missing)", details={"reason": "not_configured"})
    plan = load_plan()
    user_block = json.dumps({
        "language": language,
        "transcript": transcript[:MAX_TRANSCRIPT_CHARS],
        "known": known,
        "history": _history_block(history),
    }, ensure_ascii=False)
    # The system prompt and tool schema are the same every turn: cache them so the model does not re-read them.
    system_block = [{"type": "text", "text": system_prompt(plan), "cache_control": {"type": "ephemeral"}}]
    tools = [tool_schema(plan)]
    tools[-1] = {**tools[-1], "cache_control": {"type": "ephemeral"}}
    body = {
        "model": model,
        "max_tokens": MAX_OUTPUT_TOKENS,
        "system": system_block,
        "tools": tools,
        "tool_choice": {"type": "tool", "name": TOOL_NAME},
        "messages": [{"role": "user", "content": user_block}],
    }
    headers = {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION, "content-type": "application/json"}
    try:
        response = await http_pool.post(ANTHROPIC_URL, transport=transport, timeout_s=timeout_s, headers=headers, json=body)
    except httpx.TimeoutException as exc:
        raise RequestTimeout("intake model timed out", details={"reason": "timeout"}) from exc
    except httpx.HTTPError as exc:
        raise ProviderUnavailable("intake model network error", details={"reason": "network"}) from exc
    if response.status_code != 200:
        raise ProviderUnavailable(f"intake model returned HTTP {response.status_code}",
                                  details={"reason": "http_status", "status": response.status_code})
    try:
        payload = response.json()
    except ValueError as exc:
        raise InvalidModelOutput("response_not_json") from exc
    blocks = [b for b in (payload.get("content") or []) if isinstance(b, dict) and b.get("type") == "tool_use"
              and b.get("name") == TOOL_NAME]
    if len(blocks) != 1:
        raise InvalidModelOutput("tool_call_count")
    return validate_turn(blocks[0].get("input"), plan)
