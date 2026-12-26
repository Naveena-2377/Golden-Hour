"""Sarvam speech-to-text adapter (Saaras). Owner: M1. Disabled unless ENABLE_REAL_VOICE=true.

Endpoint (docs.sarvam.ai speech-to-text, fetched 2026-12-19): POST https://api.sarvam.ai/speech-to-text,
multipart form with fields model, file and input_audio_codec=pcm_s16le, header api-subscription-key.
The documented REST endpoint is not streaming. This adapter buffers up to MAX_BUFFER_SECONDS of PCM,
then emits one final transcript. It emits no partials. NOT tested against the live API in this build.
"""
from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from typing import Any

import httpx

from core_v2 import http_pool
from core_v2.errors import InvalidRequest, ProviderUnavailable, RequestTimeout
from core_v2.providers.base import (
    ENABLE_REAL_VOICE_ENV,
    MAX_INPUT_FRAME_BYTES,
    PCM_BYTES_PER_SAMPLE,
    PCM_CHANNELS,
    PCM_SAMPLE_RATE_HZ,
    PROVIDER_TIMEOUT_S,
    TranscriptEvent,
    require_real_provider,
)

SARVAM_STT_URL = "https://api.sarvam.ai/speech-to-text"
MAX_BUFFER_SECONDS = 30
MAX_BUFFER_BYTES = MAX_BUFFER_SECONDS * PCM_SAMPLE_RATE_HZ * PCM_CHANNELS * PCM_BYTES_PER_SAMPLE


def check_pcm_frame(chunk: bytes) -> None:
    """Protocol frame rules: at most 1 second per frame and an even byte count (16-bit samples)."""
    if len(chunk) > MAX_INPUT_FRAME_BYTES:
        raise InvalidRequest(f"frame larger than {MAX_INPUT_FRAME_BYTES} bytes")
    if len(chunk) % PCM_BYTES_PER_SAMPLE:
        raise InvalidRequest("pcm_s16le frames must have an even byte count")


class SarvamSTT:
    """Buffered Saaras v4 adapter. Reads SARVAM_API_KEY and SARVAM_STT_MODEL at call time only."""

    def __init__(self, *, timeout_s: float = PROVIDER_TIMEOUT_S, transport: httpx.AsyncBaseTransport | None = None):
        self._timeout_s = timeout_s
        self._transport = transport

    def __repr__(self) -> str:
        return f"SarvamSTT(timeout_s={self._timeout_s})"

    async def stream(
        self, audio: AsyncIterator[bytes], *, language: str, idle_timeout_s: float = PROVIDER_TIMEOUT_S
    ) -> AsyncIterator[TranscriptEvent]:
        require_real_provider(ENABLE_REAL_VOICE_ENV, "SarvamSTT")
        key = os.environ.get("SARVAM_API_KEY", "")
        model = os.environ.get("SARVAM_STT_MODEL", "")
        if not key or not model:
            raise ProviderUnavailable("Sarvam STT is not configured (key or model missing)",
                                      details={"reason": "not_configured"})
        buffer = bytearray()
        iterator = audio.__aiter__()
        while True:
            try:
                chunk = await asyncio.wait_for(iterator.__anext__(), timeout=idle_timeout_s)
            except StopAsyncIteration:
                break
            except TimeoutError as exc:
                raise RequestTimeout("audio input stalled") from exc
            check_pcm_frame(chunk)
            if len(buffer) + len(chunk) > MAX_BUFFER_BYTES:
                raise InvalidRequest(f"turn longer than {MAX_BUFFER_SECONDS} seconds")
            buffer.extend(chunk)
        if not buffer:
            return
        text = await self._transcribe(bytes(buffer), key=key, model=model)
        yield TranscriptEvent(kind="final", text=text[:4000], language=None)

    async def transcribe_pcm(self, pcm: bytes, *, language_code: str | None = None) -> str:
        """One-shot transcript of a whole utterance (16 kHz mono pcm_s16le). Used by the intake mic button."""
        require_real_provider(ENABLE_REAL_VOICE_ENV, "SarvamSTT")
        key = os.environ.get("SARVAM_API_KEY", "")
        model = os.environ.get("SARVAM_STT_MODEL", "")
        if not key or not model:
            raise ProviderUnavailable("Sarvam STT is not configured (key or model missing)",
                                      details={"reason": "not_configured"})
        return await self._transcribe(pcm, key=key, model=model, language_code=language_code)

    async def _transcribe(self, pcm: bytes, *, key: str, model: str, language_code: str | None = None) -> str:
        headers = {"api-subscription-key": key}
        form: dict[str, Any] = {"model": model, "input_audio_codec": "pcm_s16le"}
        if language_code:
            form["language_code"] = language_code  # e.g. ta-IN, en-IN. Without it Sarvam guesses the language.
        files = {"file": ("turn.pcm", pcm, "application/octet-stream")}
        try:
            response = await http_pool.post(SARVAM_STT_URL, transport=self._transport, timeout_s=self._timeout_s,
                                            headers=headers, data=form, files=files)
        except httpx.TimeoutException as exc:
            raise RequestTimeout("Sarvam STT timed out") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailable("Sarvam STT network error", details={"reason": "network"}) from exc
        if response.status_code != 200:
            raise ProviderUnavailable(f"Sarvam STT returned HTTP {response.status_code}",
                                      details={"reason": "http_status", "status": response.status_code})
        try:
            body = response.json()
        except ValueError as exc:
            raise ProviderUnavailable("Sarvam STT returned invalid JSON", details={"reason": "bad_response"}) from exc
        transcript = body.get("transcript") if isinstance(body, dict) else None
        if not isinstance(transcript, str):
            raise ProviderUnavailable("Sarvam STT response had no transcript", details={"reason": "bad_response"})
        return transcript
