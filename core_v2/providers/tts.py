"""Sarvam text-to-speech adapter (Bulbul). Owner: M1. Disabled unless ENABLE_REAL_VOICE=true.

Endpoint (docs.sarvam.ai text-to-speech, fetched 2026-12-19): POST https://api.sarvam.ai/text-to-speech,
JSON body with text, language_code, model, output_audio_codec and speech_sample_rate; header
api-subscription-key. The response is JSON with base64 audio in "audios". This adapter requests linear16
at TTS_SAMPLE_RATE_HZ (24000 Hz) with speaker shubh, pace 1.0, loudness 1.0 and pitch 0.0. The live check in
scripts/v2/verify_providers.py returned raw PCM without a header; the sample rate was not independently proven.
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
    TTS_CHUNK_BYTES,
    require_real_provider,
)

SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"
SARVAM_TTS_STREAM_URL = "https://api.sarvam.ai/text-to-speech/stream"
# Normalises numbers and English words (for example 108) before synthesis; the playground default is off.
TTS_PREPROCESS = True
# Documented Sarvam language codes. Tanglish is romanised Tamil; it is spoken with the en-IN voice here.
LANGUAGE_CODES = {"en": "en-IN", "ta": "ta-IN", "tanglish": "en-IN"}
# Voice settings from the Sarvam playground defaults (pace 1.00x, loudness 1.0x, pitch 0.0, 24 kHz,
# default codec) on bulbul:v4-flash. Speaker deven_en_conversation: "shubh" is not a v4-flash speaker.
# Output is linear16 PCM, so no bitrate applies.
TTS_SPEAKER = "deven_en_conversation"
TTS_PACE = 1.0
TTS_LOUDNESS = 1.0
TTS_PITCH = 0.0
TTS_SAMPLE_RATE_HZ = 24_000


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
            "speaker": TTS_SPEAKER,
            "pace": TTS_PACE,
            "loudness": TTS_LOUDNESS,
            "pitch": TTS_PITCH,
            "output_audio_codec": "linear16",
            "speech_sample_rate": TTS_SAMPLE_RATE_HZ,
            "enable_preprocessing": TTS_PREPROCESS,
        }
        try:
            response = await http_pool.post(SARVAM_TTS_URL, transport=self._transport, timeout_s=self._timeout_s,
                                            headers=headers, json=body)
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

    async def stream(self, text: str, *, language: str) -> AsyncIterator[bytes]:
        """Raw 16-bit PCM at TTS_SAMPLE_RATE_HZ as Sarvam produces it (HTTP stream). Audio starts before the whole
        reply is synthesised. Strips a RIFF/WAVE header if the provider adds one."""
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
            "speaker": TTS_SPEAKER,
            "pace": TTS_PACE,
            "loudness": TTS_LOUDNESS,
            "pitch": TTS_PITCH,
            "output_audio_codec": "linear16",
            "speech_sample_rate": TTS_SAMPLE_RATE_HZ,
            "enable_preprocessing": TTS_PREPROCESS,
        }
        own_client = self._transport is not None
        client = httpx.AsyncClient(transport=self._transport, timeout=self._timeout_s) if own_client else http_pool.shared_client()
        try:
            async with client.stream("POST", SARVAM_TTS_STREAM_URL, headers=headers, json=body, timeout=self._timeout_s) as response:
                if response.status_code != 200:
                    await response.aread()
                    raise ProviderUnavailable(f"Sarvam TTS stream returned HTTP {response.status_code}",
                                              details={"reason": "http_status", "status": response.status_code})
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
            raise RequestTimeout("Sarvam TTS stream timed out") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailable("Sarvam TTS stream network error", details={"reason": "network"}) from exc
        finally:
            if own_client:
                await client.aclose()
