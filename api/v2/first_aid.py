"""Bystander first-aid card selection (POST /v2/guidance with a free-text report). Owner: M2.

Design (owner decision 2026-12-20):
- Card metadata (ids, scenario labels, titles, source URL, publisher, retrieval date, snapshot sha256 and a
  sha256 per passage) is tracked in config/v2/first_aid_cards.yaml. The passage text is NOT tracked: IFRC 2020
  licence has no distribution permission. It is read from the git-ignored local file
  data/statewide/raw/downloads-2026-12-20/guidance/first_aid_cards.local.yaml and verified against the hashes.
  Without that file the state is not_configured.
- The model SELECTS one card_id from the closed list, or "none". It never writes or edits instruction text.
- The model is called only when ENABLE_REAL_LLM is true. Otherwise the state is not_configured.
- No card matches, the model is unavailable, or no sourced card exists for the language: state unavailable.
  Model output outside the closed list: state error. There is never a stand-in text.
- Every response carries the not-clinically-approved label and the emergency number. Calling 108 is a
  simulation in this build.
"""
from __future__ import annotations

import hashlib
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
# Passage text is never tracked. It lives in this git-ignored local file (IFRC 2020 licence: no distribution
# permission). When absent, the guidance route returns not_configured.
LOCAL_CARDS_PATH = (REPO_ROOT / "data" / "statewide" / "raw" / "downloads-2026-12-20" / "guidance"
                    / "first_aid_cards.local.yaml")
NOT_LICENSED_REASON = ("first-aid text is not licensed for distribution in this build; "
                       "local source content missing")
NOT_LICENSED_MESSAGE = ("First-aid instruction text is not available in this build. "
                        "Call 108 or follow the operator's instructions.")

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
CARD_KEYS = {"card_id", "scenario", "title", "source_id", "source_section", "language", "passage_sha256"}
LOCAL_TOP_LEVEL_KEYS = {"schema_version", "note", "cards"}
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
        hashes = card["passage_sha256"]
        if not isinstance(hashes, list) or not hashes:
            raise CardSchemaError(f"card {cid} needs at least one passage_sha256")
        for digest in hashes:
            if not isinstance(digest, str) or not SHA256_PATTERN.match(digest):
                raise CardSchemaError(f"card {cid} passage_sha256 must be 64 lowercase hex characters")
    return data


def validate_local_file(data: Any, tracked: dict[str, Any]) -> dict[str, list[str]]:
    """Check the local passage file against the tracked card file. Returns card_id -> passages.

    Every passage must match its tracked sha256 exactly (UTF-8). A mismatch is an error, not an absence:
    the file exists but does not match the reviewed card, so nothing is served from it.
    """
    if not isinstance(data, dict) or set(data) != LOCAL_TOP_LEVEL_KEYS:
        raise CardSchemaError(f"local card file top-level keys must be {sorted(LOCAL_TOP_LEVEL_KEYS)}")
    if data["schema_version"] != 1:
        raise CardSchemaError("local card file schema_version must be 1")
    expected = {card["card_id"]: card["passage_sha256"] for card in tracked["cards"]}
    seen: dict[str, list[str]] = {}
    for entry in data["cards"] or []:
        if not isinstance(entry, dict) or set(entry) != {"card_id", "passages"}:
            raise CardSchemaError("each local card entry must have exactly card_id and passages")
        cid = entry["card_id"]
        if cid not in expected:
            raise CardSchemaError(f"local card {cid} is not in the tracked card file")
        if cid in seen:
            raise CardSchemaError(f"duplicate local card {cid}")
        passages = entry["passages"]
        if not isinstance(passages, list) or len(passages) != len(expected[cid]):
            raise CardSchemaError(f"local card {cid} passage count does not match the tracked file")
        for passage, digest in zip(passages, expected[cid]):
            if not isinstance(passage, str) or not passage.strip():
                raise CardSchemaError(f"local card {cid} has an empty passage")
            if hashlib.sha256(passage.encode("utf-8")).hexdigest() != digest:
                raise CardSchemaError(f"local card {cid} passage does not match its tracked sha256")
        seen[cid] = list(passages)
    missing = sorted(set(expected) - set(seen))
    if missing:
        raise CardSchemaError(f"local card file is missing cards: {', '.join(missing)}")
    return seen


@lru_cache(maxsize=4)
def _load_tracked(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as handle:
        return validate_card_file(yaml.safe_load(handle))


def load_cards(path: str | None = None, local_path: Path | None = None) -> dict[str, Any]:
    """Tracked card metadata plus the local passage text when that file is present.

    Each card gets passages (a list) when the local file is present and verified, or None when it is absent.
    The top-level key local_content is "present" or "absent". Raises CardSchemaError when the local file
    exists but does not match the tracked sha256 values. The local path is read at call time.
    """
    tracked = _load_tracked(str(CARDS_PATH if path is None else path))
    local = LOCAL_CARDS_PATH if local_path is None else local_path
    cards = [dict(card, passages=None) for card in tracked["cards"]]
    result = {**tracked, "cards": cards, "local_content": "absent"}
    if local.exists():
        with open(local, encoding="utf-8") as handle:
            passages = validate_local_file(yaml.safe_load(handle), tracked)
        for card in cards:
            card["passages"] = passages[card["card_id"]]
        result["local_content"] = "present"
    return result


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
    if data["local_content"] != "present":
        return _response("not_configured", language=language, label=label, reason=NOT_LICENSED_REASON,
                         message=NOT_LICENSED_MESSAGE)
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
