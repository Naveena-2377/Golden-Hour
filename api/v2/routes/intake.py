"""POST /v2/intake/turn, /v2/intake/transcribe, /v2/intake/speak. Owner: M2 (routes), intake model in core_v2/intake.py.

turn: one model turn. The model records facts and names at most one approved question; the server validates it.
transcribe: 16 kHz mono PCM from the phone's mic, turned into text by Sarvam (saaras). Nothing is stored.
speak: the reply turned into speech by Sarvam (bulbul), returned as WAV.

Every route refuses when its provider flag is off, so the app falls back to on-device questions.
"""
from __future__ import annotations

import io
import wave
from collections import OrderedDict
from typing import Any, Literal

from fastapi import APIRouter, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from core_v2.errors import InvalidRequest, ProviderUnavailable
from core_v2.intake import MAX_TRANSCRIPT_CHARS, allowed_options, run_turn
from core_v2.providers.base import ENABLE_REAL_VOICE_ENV, real_provider_enabled
from core_v2.providers.stt import SarvamSTT
from core_v2.providers.tts import TTS_SAMPLE_RATE_HZ
from core_v2.providers.tts_fallback import FallbackTTS

router = APIRouter(tags=["intake"])

MAX_PCM_BYTES = 16_000 * 2 * 30          # 30 seconds of 16 kHz mono 16-bit audio (Sarvam REST limit per request)
MAX_SPEAK_CHARS = 400


class HistoryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["bystander", "assistant"]
    text: str = Field(max_length=MAX_TRANSCRIPT_CHARS)


class TurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transcript: str = Field(min_length=1, max_length=MAX_TRANSCRIPT_CHARS)
    language: Literal["en", "ta", "tanglish"]
    known: dict[str, Any] = Field(default_factory=dict)
    history: list[HistoryItem] = Field(default_factory=list, max_length=12)


class SpeakRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=MAX_SPEAK_CHARS)
    language: Literal["en", "ta", "tanglish"]


def _sanitize_known(known: dict[str, Any]) -> dict[str, Any]:
    """Only approved question ids with approved values reach the model. Anything else is dropped."""
    options = allowed_options()
    clean: dict[str, Any] = {}
    for qid, value in known.items():
        if qid not in options:
            continue
        if qid == "signs" and isinstance(value, list):
            clean[qid] = [v for v in value if isinstance(v, str) and v in options[qid]][:20]
        elif qid == "poison_detail" and isinstance(value, str):
            clean[qid] = value[:120]
        elif isinstance(value, str) and value in options[qid]:
            clean[qid] = value
    return clean


def _wav(pcm: bytes, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def _mock_refusal(request: Request) -> None:
    if request.app.state.v2_settings.is_mock:
        raise ProviderUnavailable("intake is not_configured in mock mode", details={"reason": "mock_mode"})


@router.post("/v2/intake/turn", summary="One intake turn: facts and at most one next approved question")
async def post_intake_turn(body: TurnRequest, request: Request) -> dict:
    _mock_refusal(request)
    return await run_turn(
        transcript=body.transcript,
        language=body.language,
        known=_sanitize_known(body.known),
        history=[h.model_dump() for h in body.history],
    )


# Sarvam language codes for the three app languages. Tanglish is spoken as English-India, as in the TTS adapter.
STT_LANGUAGE_CODES = {"en": "en-IN", "ta": "ta-IN", "tanglish": "en-IN"}


@router.post("/v2/intake/transcribe", summary="Speech to text for one utterance (16 kHz mono pcm_s16le)")
async def post_intake_transcribe(request: Request, language: Literal["en", "ta", "tanglish"] | None = None) -> dict:
    _mock_refusal(request)
    if not real_provider_enabled(ENABLE_REAL_VOICE_ENV):
        raise ProviderUnavailable("speech is not_configured: ENABLE_REAL_VOICE is false", details={"reason": "provider_disabled"})
    pcm = await request.body()
    if not pcm or len(pcm) > MAX_PCM_BYTES or len(pcm) % 2:
        raise InvalidRequest("audio must be 1 to 30 seconds of 16-bit mono PCM")
    transcript = await SarvamSTT().transcribe_pcm(pcm, language_code=STT_LANGUAGE_CODES.get(language or ""))
    return {"transcript": transcript[:MAX_TRANSCRIPT_CHARS]}


# Successful WAV replies, keyed by (language, text). The app prefetches the same greeting on every page load, so
# without this each visit would spend a fresh TTS generation on identical text. Bounded; failures are never cached.
_SPEAK_CACHE: "OrderedDict[tuple[str, str], bytes]" = OrderedDict()
SPEAK_CACHE_MAX = 64


@router.post("/v2/intake/speak", summary="Reply as speech (WAV)")
async def post_intake_speak(body: SpeakRequest, request: Request) -> Response:
    _mock_refusal(request)
    key = (body.language, body.text)
    cached = _SPEAK_CACHE.get(key)
    if cached is not None:
        _SPEAK_CACHE.move_to_end(key)
        return Response(content=cached, media_type="audio/wav", headers={"X-Speech-Cache": "hit"})
    chunks = [chunk async for chunk in FallbackTTS().synthesize(body.text, language=body.language)]
    pcm = b"".join(chunks)
    if not pcm:
        raise ProviderUnavailable("speech returned no audio", details={"reason": "empty"})
    wav = _wav(pcm, TTS_SAMPLE_RATE_HZ)
    _SPEAK_CACHE[key] = wav
    if len(_SPEAK_CACHE) > SPEAK_CACHE_MAX:
        _SPEAK_CACHE.popitem(last=False)
    return Response(content=wav, media_type="audio/wav", headers={"X-Speech-Cache": "miss"})


@router.post("/v2/intake/speak-stream", summary="Reply as streamed raw PCM (24 kHz, 16-bit mono)")
async def post_intake_speak_stream(body: SpeakRequest, request: Request) -> StreamingResponse:
    """Audio starts as Sarvam produces it. A failure before the first byte is a normal JSON error (503)."""
    _mock_refusal(request)
    source = FallbackTTS().stream(body.text, language=body.language)
    try:
        first = await source.__anext__()
    except StopAsyncIteration:
        raise ProviderUnavailable("speech returned no audio", details={"reason": "empty"})

    async def relay():
        try:
            yield first
            async for chunk in source:
                yield chunk
        finally:
            await source.aclose()

    return StreamingResponse(relay(), media_type="audio/pcm", headers={"X-Sample-Rate": str(TTS_SAMPLE_RATE_HZ)})


@router.get("/v2/first-aid/cards/{card_id}", summary="One sourced English first-aid card (passages from the local source file)")
def get_first_aid_card(card_id: str) -> dict:
    """Passage text lives only in the git-ignored local file (IFRC 2020 licence). Tamil cards are not sourced, so none are served."""
    from api.v2.first_aid import _public_card, load_cards

    data = load_cards()
    if data["local_content"] != "present":
        return {"state": "not_configured", "reason": "local_content_absent", "card": None}
    sources = {src["source_id"]: src for src in data["sources"]}
    card = next((c for c in data["cards"] if c["card_id"] == card_id and c["language"] == "en"), None)
    if card is None:
        return {"state": "unavailable", "reason": "no_such_card", "card": None}
    return {"state": "selected", "reason": None, "card": _public_card(card, sources)}
