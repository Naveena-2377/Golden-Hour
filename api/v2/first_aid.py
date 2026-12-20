"""Bystander first-aid card selection (POST /v2/guidance with a free-text report). Owner: M2.

Design (owner decision 2026-12-20):
- Instruction text lives only in config/v2/first_aid_cards.yaml. Each card is copied verbatim from a
  downloaded, named source and carries the source URL, publisher, retrieval date and snapshot sha256.
- The model SELECTS one card_id from the closed list, or "none". It never writes or edits instruction text.
- The model is called only when ENABLE_REAL_LLM is true. Otherwise the state is not_configured.
- No card matches, the model is unavailable, or no sourced card exists for the language: state unavailable.
  Model output outside the closed list: state error. There is never a stand-in text.
- Every response carries the not-clinically-approved label and the emergency number. Calling 108 is a
  simulation in this build.
"""
from __future__ import annotations

import re
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Protocol

import yaml
from pydantic import BaseModel, ConfigDict, Field

from core_v2.errors import CoreError, ProviderUnavailable
from core_v2.providers.base import ENABLE_REAL_LLM_ENV, real_provider_enabled

REPO_ROOT = Path(__file__).resolve().parents[2]
CARDS_PATH = REPO_ROOT / "config" / "v2" / "first_aid_cards.yaml"

EMERGENCY_NUMBER = "108"
EMERGENCY_MODE = "simulation"
TAMIL_UNAVAILABLE = "Tamil guidance not available from a sourced document"
NO_MATCH_MESSAGE = "No sourced first-aid card matches this report. Call 108 or follow the operator's instructions."
MODEL_UNAVAILABLE_MESSAGE = "First-aid selection is unavailable right now. Call 108 or follow the operator's instructions."
DISABLED_MESSAGE = "First-aid selection is not configured in this server. Set ENABLE_REAL_LLM=true to enable it."

# Closed scenario list. A card may only use one of these. other_or_unsure has no card by design.
SCENARIOS = frozenset({
    "unconscious_but_breathing", "not_breathing_cpr", "severe_bleeding", "choking", "burns", "fracture",
    "suspected_spinal_injury", "seizure", "heat_illness", "poisoning",
})
LANGUAGES = frozenset({"en", "ta", "tanglish"})
CARD_ID_PATTERN = re.compile(r"^fa_[a-z0-9_]{3,60}$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
TOP_LEVEL_KEYS = {"schema_version", "label", "emergency_number", "sources", "cards"}
SOURCE_KEYS = {
    "source_id", "name", "publisher", "url", "language", "retrieved_on", "robots_check", "licence_status",
    "snapshot_pdf", "snapshot_pdf_sha256", "snapshot_text", "snapshot_text_sha256",
}
CARD_KEYS = {"card_id", "scenario", "title", "source_id", "source_section", "language", "passages"}
EXPECTED_LABEL = ("Published first-aid guidance. Not clinically approved for this app. "
                  "Follow the instructions of the 108 operator or the ambulance team first.")


class CardSchemaError(ValueError):
    """The card file does not match the schema. Raised at load time."""


class FirstAidRequest(BaseModel):
    """Free-text situation report from the bystander. Unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid")

    report: str = Field(min_length=1, max_length=1000)
    language: Literal["en", "ta", "tanglish"]


class FirstAidSelector(Protocol):
    async def select_first_aid_card(self, *, report: str, language: str, card_ids: tuple[str, ...]) -> str:
        """Return one card id from card_ids or "none". Raises ProviderUnavailable or CoreError on failure."""


def validate_card_file(data: Any) -> dict[str, Any]:
    """Validate the parsed card file. Returns the data. Raises CardSchemaError with the first problem found."""
    if not isinstance(data, dict):
        raise CardSchemaError("card file must be a mapping")
    if set(data) != TOP_LEVEL_KEYS:
        raise CardSchemaError(f"top-level keys must be {sorted(TOP_LEVEL_KEYS)}")
    if data["schema_version"] != 1:
        raise CardSchemaError("schema_version must be 1")
    if data["label"] != EXPECTED_LABEL:
        raise CardSchemaError("label does not match the required not-clinically-approved text")
    if data["emergency_number"] != EMERGENCY_NUMBER:
        raise CardSchemaError("emergency_number must be 108")

    sources = data["sources"]
    if not isinstance(sources, list) or not sources:
        raise CardSchemaError("sources must be a non-empty list")
    source_ids: set[str] = set()
    for src in sources:
        if not isinstance(src, dict) or set(src) != SOURCE_KEYS:
            raise CardSchemaError("each source must have exactly the required keys")
        if src["source_id"] in source_ids:
            raise CardSchemaError(f"duplicate source_id {src['source_id']}")
        source_ids.add(src["source_id"])
        if not str(src["url"]).startswith("https://"):
            raise CardSchemaError(f"source {src['source_id']} url must be https")
        if src["language"] not in {"en", "ta"}:
            raise CardSchemaError(f"source {src['source_id']} language must be en or ta")
        try:
            date.fromisoformat(str(src["retrieved_on"]))
        except ValueError as exc:
            raise CardSchemaError(f"source {src['source_id']} retrieved_on must be an ISO date") from exc
        for key in ("snapshot_pdf_sha256", "snapshot_text_sha256"):
            if not SHA256_PATTERN.match(str(src[key])):
                raise CardSchemaError(f"source {src['source_id']} {key} must be 64 lowercase hex characters")

    cards = data["cards"]
    if not isinstance(cards, list):
        raise CardSchemaError("cards must be a list")
    card_ids: set[str] = set()
    scenarios: set[str] = set()
    for card in cards:
        if not isinstance(card, dict) or set(card) != CARD_KEYS:
            raise CardSchemaError("each card must have exactly the required keys")
        cid = card["card_id"]
        if not isinstance(cid, str) or not CARD_ID_PATTERN.match(cid):
            raise CardSchemaError(f"card_id {cid!r} is not a valid id")
        if cid in card_ids:
            raise CardSchemaError(f"duplicate card_id {cid}")
        card_ids.add(cid)
        if card["scenario"] not in SCENARIOS:
            raise CardSchemaError(f"card {cid} scenario is not in the closed list")
        if card["scenario"] in scenarios:
            raise CardSchemaError(f"scenario {card['scenario']} has more than one card")
        scenarios.add(card["scenario"])
        if card["source_id"] not in source_ids:
            raise CardSchemaError(f"card {cid} references an unknown source")
        if card["language"] not in {"en", "ta"}:
            raise CardSchemaError(f"card {cid} language must be en or ta")
        source_lang = next(s["language"] for s in sources if s["source_id"] == card["source_id"])
        if source_lang != card["language"]:
            raise CardSchemaError(f"card {cid} language does not match its source")
        if not isinstance(card["title"], str) or not card["title"].strip():
            raise CardSchemaError(f"card {cid} needs a title")
        passages = card["passages"]
        if not isinstance(passages, list) or not passages:
            raise CardSchemaError(f"card {cid} needs at least one passage")
        for passage in passages:
            if not isinstance(passage, str) or not passage.strip():
                raise CardSchemaError(f"card {cid} has an empty passage")
            if len(passage) > 600:
                raise CardSchemaError(f"card {cid} passage is longer than 600 characters")
    return data


@lru_cache(maxsize=1)
def load_cards(path: str = str(CARDS_PATH)) -> dict[str, Any]:
    """Parse and validate the card file once. Raises CardSchemaError if malformed."""
    with open(path, encoding="utf-8") as handle:
        return validate_card_file(yaml.safe_load(handle))


def _public_card(card: dict[str, Any], sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    src = sources[card["source_id"]]
    return {
        "card_id": card["card_id"],
        "scenario": card["scenario"],
        "title": card["title"],
        "language": card["language"],
        "passages": list(card["passages"]),
        "source": {
            "source_id": src["source_id"],
            "name": src["name"],
            "publisher": src["publisher"],
            "url": src["url"],
            "section": card["source_section"],
            "retrieved_on": str(src["retrieved_on"]),
            "snapshot_sha256": src["snapshot_pdf_sha256"],
        },
    }


def _response(state: str, *, language: str, label: str, card: dict | None = None,
              reason: str | None = None, message: str | None = None) -> dict[str, Any]:
    return {
        "state": state,
        "language": language,
        "label": label,
        "card": card,
        "reason": reason,
        "message": message,
        "emergency_call": {"number": EMERGENCY_NUMBER, "mode": EMERGENCY_MODE},
    }


async def select_first_aid(request: FirstAidRequest, *, selector: FirstAidSelector | None,
                           cards: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return a first-aid response. States: selected | unavailable | not_configured | error.

    The selector is called only when ENABLE_REAL_LLM is true and the language has a sourced card set.
    """
    data = cards if cards is not None else load_cards()
    label = data["label"]
    language = request.language
    if not real_provider_enabled(ENABLE_REAL_LLM_ENV):
        return _response("not_configured", language=language, label=label, reason="provider_disabled",
                         message=DISABLED_MESSAGE)
    if language != "en":
        return _response("unavailable", language=language, label=label, reason="no_sourced_card",
                         message=TAMIL_UNAVAILABLE)

    sources = {src["source_id"]: src for src in data["sources"]}
    english = [card for card in data["cards"] if card["language"] == "en"]
    by_id = {card["card_id"]: card for card in english}
    if not english or selector is None:
        return _response("unavailable", language=language, label=label, reason="model_unavailable",
                         message=MODEL_UNAVAILABLE_MESSAGE)
    try:
        chosen = await selector.select_first_aid_card(
            report=request.report, language=language, card_ids=tuple(by_id))
    except CoreError as exc:
        details = getattr(exc, "details", None) or {}
        if details.get("reason") == "invalid_model_output":
            return _response("error", language=language, label=label, reason="invalid_model_output",
                             message="The model reply was rejected. Call 108 or follow the operator's instructions.")
        if not isinstance(exc, ProviderUnavailable) and details.get("reason") != "timeout":
            raise
        return _response("unavailable", language=language, label=label, reason="model_unavailable",
                         message=MODEL_UNAVAILABLE_MESSAGE)

    if chosen == "none":
        return _response("unavailable", language=language, label=label, reason="no_matching_card",
                         message=NO_MATCH_MESSAGE)
    if chosen not in by_id:
        return _response("error", language=language, label=label, reason="invalid_model_output",
                         message="The model reply was rejected. Call 108 or follow the operator's instructions.")
    return _response("selected", language=language, label=label, card=_public_card(by_id[chosen], sources))
