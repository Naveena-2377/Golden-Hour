"""Sarvam text-to-speech adapter (Bulbul). Owner: M1. Disabled unless ENABLE_REAL_VOICE=true.

Endpoint (docs.sarvam.ai text-to-speech, fetched 2026-12-19): POST https://api.sarvam.ai/text-to-speech,
JSON body with text, language_code, model, output_audio_codec and speech_sample_rate; header
api-subscription-key. The response is JSON with base64 audio in "audios". This adapter requests linear16
at 16000 Hz, which matches the protocol's output format. The live check in scripts/v2/verify_providers.py
returned raw PCM without a header, 16 kHz was requested, and the sample rate was not independently proven.
"""
from __future__ import annotations

import base64
import os
from collections.abc import AsyncIterator

import httpx

from core_v2.errors import InvalidRequest, ProviderUnavailable, RequestTimeout
from core_v2.providers.base import (
    ENABLE_REAL_VOICE_ENV,
    LANGUAGES,
    PCM_SAMPLE_RATE_HZ,
    PROVIDER_TIMEOUT_S,
    TEXT_MAX_CHARS,
    TTS_CHUNK_BYTES,
    require_real_provider,
)

SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"
# Documented Sarvam language codes. Tanglish is romanised Tamil; it is spoken with the en-IN voice here.
LANGUAGE_CODES = {"en": "en-IN", "ta": "ta-IN", "tanglish": "en-IN"}


def pcm_from_response_audio(audio: bytes) -> bytes:
    """Return raw PCM. Strips a RIFF/WAVE header if the provider added one."""
    if audio[:4] == b"RIFF" and audio[8:12] == b"WAVE":
        index = audio.find(b"data")
        if index < 0:
            raise ProviderUnavailable("TTS audio has no data chunk", details={"reason": "bad_response"})
        return audio[index + 8:]
    return audio


def chunk_pcm(pcm: bytes, size: int = TTS_CHUNK_BYTES) -> list[bytes]:
    if len(pcm) % 2:
        pcm = pcm[:-1]
    return [pcm[i:i + size] for i in range(0, len(pcm), size)]


class SarvamTTS:
    """Bulbul adapter. Reads SARVAM_API_KEY and SARVAM_TTS_MODEL at call time only."""

    def __init__(self, *, timeout_s: float = PROVIDER_TIMEOUT_S, transport: httpx.AsyncBaseTransport | None = None):
        self._timeout_s = timeout_s
        self._transport = transport

    def __repr__(self) -> str:
        return f"SarvamTTS(timeout_s={self._timeout_s})"

    async def synthesize(self, text: str, *, language: str) -> AsyncIterator[bytes]:
        require_real_provider(ENABLE_REAL_VOICE_ENV, "SarvamTTS")
        if language not in LANGUAGES:
            raise InvalidRequest(f"unsupported language {language!r}")
        if not text or len(text) > TEXT_MAX_CHARS:
            raise InvalidRequest("text must be 1 to 2000 characters")
        key = os.environ.get("SARVAM_API_KEY", "")
        model = os.environ.get("SARVAM_TTS_MODEL", "")
        if not key or not model:
            raise ProviderUnavailable("Sarvam TTS is not configured (key or model missing)",
                                      details={"reason": "not_configured"})
        headers = {"api-subscription-key": key, "content-type": "application/json"}
        body = {
            "text": text,
            "language_code": LANGUAGE_CODES[language],
            "model": model,
            "output_audio_codec": "linear16",
            "speech_sample_rate": PCM_SAMPLE_RATE_HZ,
        }
        try:
            async with httpx.AsyncClient(timeout=self._timeout_s, transport=self._transport) as client:
                response = await client.post(SARVAM_TTS_URL, headers=headers, json=body)
        except httpx.TimeoutException as exc:
            raise RequestTimeout("Sarvam TTS timed out") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailable("Sarvam TTS network error", details={"reason": "network"}) from exc
        if response.status_code != 200:
            raise ProviderUnavailable(f"Sarvam TTS returned HTTP {response.status_code}",
                                      details={"reason": "http_status", "status": response.status_code})
        try:
            body = response.json()
            audios = body.get("audios") if isinstance(body, dict) else None
            audio = base64.b64decode(audios[0])
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ProviderUnavailable("Sarvam TTS response had no audio", details={"reason": "bad_response"}) from exc
        for chunk in chunk_pcm(pcm_from_response_audio(audio)):
            yield chunk
