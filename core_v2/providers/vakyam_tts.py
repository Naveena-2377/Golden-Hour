"""Vakyam AI text-to-speech adapter. Replaces Sarvam Bulbul for TTS only. Disabled unless ENABLE_REAL_VOICE=true.

Endpoints and fields come from the official Python SDK `vakyamai` 0.1.8, the latest on PyPI (source read 2026-12-25).
SDK 0.1.8 sends the wire field `voice`; 0.1.6 sent `voice_name`. The live API accepts both.
  - base URL https://api.vakyam.ai
  - auth: header `Authorization: Bearer <VAKYAM_API_KEY>`
  - POST /v1/tts/generate  JSON {text, model_id, voice, language, output_format, sample_rate, speed};
    response JSON {audio (base64), format, duration_seconds, characters_used}
  - POST /v1/tts/stream    same JSON body; response body is the raw audio bytes
  - languages: ta-IN, en-IN (and others the SDK lists); model: raaga-v1
The adapter asks for 16-bit PCM at 24 kHz so it matches the Sarvam interface (TextToSpeech protocol) and the
existing /v2 speak endpoints. Config is read from the environment at call time: VAKYAM_API_KEY (secret),
VAKYAM_VOICE_NAME (required, chosen from GET /v1/voices), VAKYAM_TTS_MODEL (default raaga-v1).

Not verified live yet: the voice name, Tanglish pronunciation, latency. See docs/v2/09_PROVIDERS.md.
"""
from __future__ import annotations

import base64
import os
from collections.abc import AsyncIterator

import httpx

from core_v2 import http_pool
from core_v2.errors import InvalidRequest, ProviderUnavailable, RequestTimeout
from core_v2.providers.base import (
    ENABLE_REAL_VOICE_ENV,
    LANGUAGES,
    PROVIDER_TIMEOUT_S,
    TEXT_MAX_CHARS,
    require_real_provider,
)
from core_v2.providers.tts import TTS_SAMPLE_RATE_HZ, chunk_pcm, pcm_from_response_audio

VAKYAM_BASE_URL = "https://api.vakyam.ai"
VAKYAM_GENERATE_URL = VAKYAM_BASE_URL + "/v1/tts/generate"
VAKYAM_STREAM_URL = VAKYAM_BASE_URL + "/v1/tts/stream"
# Tanglish is romanised Tamil. It is sent as en-IN until a live check shows which code pronounces it better.
LANGUAGE_CODES = {"en": "en-IN", "ta": "ta-IN", "tanglish": "en-IN"}
DEFAULT_MODEL = "raaga-v1"
OUTPUT_FORMAT = "pcm"
SPEED = 1.0  # Vakyam accepts 0.5 to 2.0. Left at normal pace until the voice is chosen.
_PCM_FORMATS = {"pcm", "wav"}


def _config() -> tuple[str, str, str]:
    """Return (api_key, model, voice_name). Raises ProviderUnavailable when any required value is missing."""
    key = os.environ.get("VAKYAM_API_KEY", "").strip()
    voice = os.environ.get("VAKYAM_VOICE_NAME", "").strip()
    model = os.environ.get("VAKYAM_TTS_MODEL", "").strip() or DEFAULT_MODEL
    if not key or not voice:
        # Names only, never values.
        raise ProviderUnavailable("Vakyam TTS is not configured (VAKYAM_API_KEY or VAKYAM_VOICE_NAME missing)",
                                  details={"reason": "not_configured"})
    return key, model, voice


def _payload(text: str, language: str, model: str, voice: str) -> dict:
    return {
        "text": text,
        "model_id": model,
        "voice": voice,
        "language": LANGUAGE_CODES[language],
        "output_format": OUTPUT_FORMAT,
        "sample_rate": TTS_SAMPLE_RATE_HZ,
        "speed": SPEED,
    }


def _check_request(text: str, language: str) -> None:
    if language not in LANGUAGES:
        raise InvalidRequest(f"unsupported language {language!r}")
    if not text or len(text) > TEXT_MAX_CHARS:
        raise InvalidRequest("text must be 1 to 2000 characters")


def _status_error(status: int, what: str) -> ProviderUnavailable:
    """Map an HTTP status to the same reasons the rest of core_v2 uses. Response bodies are not included."""
    reasons = {401: "auth", 403: "auth", 402: "credits", 429: "rate_limit", 503: "unavailable"}
    reason = reasons.get(status, "bad_request" if 400 <= status < 500 else "http_status")
    return ProviderUnavailable(f"Vakyam TTS {what} returned HTTP {status}",
                               details={"reason": reason, "status": status})


class VakyamTTS:
    """Vakyam AI adapter implementing the TextToSpeech protocol (synthesize, stream)."""

    def __init__(self, *, timeout_s: float = PROVIDER_TIMEOUT_S, transport: httpx.AsyncBaseTransport | None = None):
        self._timeout_s = timeout_s
        self._transport = transport

    def __repr__(self) -> str:
        return f"VakyamTTS(timeout_s={self._timeout_s})"

    async def synthesize(self, text: str, *, language: str) -> AsyncIterator[bytes]:
        require_real_provider(ENABLE_REAL_VOICE_ENV, "VakyamTTS")
        _check_request(text, language)
        key, model, voice = _config()
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        try:
            response = await http_pool.post(VAKYAM_GENERATE_URL, transport=self._transport,
                                            timeout_s=self._timeout_s, headers=headers,
                                            json=_payload(text, language, model, voice))
        except httpx.TimeoutException as exc:
            raise RequestTimeout("Vakyam TTS timed out") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailable("Vakyam TTS network error", details={"reason": "network"}) from exc
        if response.status_code != 200:
            raise _status_error(response.status_code, "generate")
        try:
            body = response.json()
            if not isinstance(body, dict) or body.get("format") not in _PCM_FORMATS:
                raise ValueError("unexpected format")
            audio = base64.b64decode(body["audio"])
        except (ValueError, KeyError, TypeError) as exc:
            raise ProviderUnavailable("Vakyam TTS response had no usable audio", details={"reason": "bad_response"}) from exc
        pcm = pcm_from_response_audio(audio)
        if not pcm:
            raise ProviderUnavailable("Vakyam TTS returned empty audio", details={"reason": "empty"})
        for chunk in chunk_pcm(pcm):
            yield chunk

    async def stream(self, text: str, *, language: str) -> AsyncIterator[bytes]:
        """Raw 16-bit PCM at TTS_SAMPLE_RATE_HZ over HTTP streaming. Strips a RIFF/WAVE header if present."""
        require_real_provider(ENABLE_REAL_VOICE_ENV, "VakyamTTS")
        _check_request(text, language)
        key, model, voice = _config()
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        own_client = self._transport is not None
        client = httpx.AsyncClient(transport=self._transport, timeout=self._timeout_s) if own_client else http_pool.shared_client()
        try:
            async with client.stream("POST", VAKYAM_STREAM_URL, headers=headers,
                                     json=_payload(text, language, model, voice), timeout=self._timeout_s) as response:
                if response.status_code != 200:
                    await response.aread()
                    raise _status_error(response.status_code, "stream")
                prefix = bytearray()
                decided = False
                async for chunk in response.aiter_bytes():
                    if not chunk:
                        continue
                    if decided:
                        yield chunk
                        continue
                    prefix.extend(chunk)
                    if len(prefix) < 12:
                        continue
                    if prefix[:4] == b"RIFF" and prefix[8:12] == b"WAVE":
                        index = prefix.find(b"data")
                        if index < 0:
                            if len(prefix) > 4096:
                                raise ProviderUnavailable("TTS audio has no data chunk", details={"reason": "bad_response"})
                            continue
                        del prefix[:index + 8]
                    decided = True
                    if prefix:
                        yield bytes(prefix)
                        prefix.clear()
                if not decided and prefix:
                    yield bytes(prefix)
        except httpx.TimeoutException as exc:
            raise RequestTimeout("Vakyam TTS stream timed out") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailable("Vakyam TTS stream network error", details={"reason": "network"}) from exc
        finally:
            if own_client:
                await client.aclose()
