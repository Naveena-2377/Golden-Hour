"""Text-to-speech with a fallback: Vakyam AI first, Sarvam Bulbul if Vakyam fails before any audio is sent.

Fallback happens only before the first audio chunk. After audio has been yielded, a failure is raised,
because replaying from the fallback would send the caller duplicated or mixed speech. InvalidRequest is never
retried, because the fallback would reject it too. Only the reason and provider name are logged, never keys
or response bodies.
"""
from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator, Callable

from core_v2.errors import InvalidRequest, ProviderUnavailable, RequestTimeout
from core_v2.providers.base import PROVIDER_TIMEOUT_S
from core_v2.providers.tts import SarvamTTS
from core_v2.providers.vakyam_tts import VakyamTTS

log = logging.getLogger("golden_hour.tts")
_FALLBACK_ON = (ProviderUnavailable, RequestTimeout)


def _dev_log(provider: str) -> None:
    """TEMPORARY development log: which provider produced this response. Set TTS_PROVIDER_LOG=1 to enable.
    Logs the provider name only. Never logs text, keys or audio. Remove before release."""
    if os.environ.get("TTS_PROVIDER_LOG", "").strip() == "1":
        log.info("tts response provider=%s", provider)


def _reason(exc: Exception) -> str:
    details = getattr(exc, "details", None) or {}
    return str(details.get("reason", type(exc).__name__))


class FallbackTTS:
    """Implements the TextToSpeech protocol (synthesize, stream) over a primary and a fallback adapter."""

    def __init__(self, *, primary=None, fallback=None, timeout_s: float = PROVIDER_TIMEOUT_S):
        self._primary = primary if primary is not None else VakyamTTS(timeout_s=timeout_s)
        self._fallback = fallback if fallback is not None else SarvamTTS(timeout_s=timeout_s)

    def __repr__(self) -> str:
        return "FallbackTTS(primary=VakyamTTS, fallback=SarvamTTS)"

    async def synthesize(self, text: str, *, language: str) -> AsyncIterator[bytes]:
        async for chunk in self._run(lambda tts: tts.synthesize(text, language=language)):
            yield chunk

    async def stream(self, text: str, *, language: str) -> AsyncIterator[bytes]:
        async for chunk in self._run(lambda tts: tts.stream(text, language=language)):
            yield chunk

    async def _run(self, open_source: Callable[[object], AsyncIterator[bytes]]) -> AsyncIterator[bytes]:
        primary = open_source(self._primary)
        try:
            first = await primary.__anext__()
        except StopAsyncIteration:
            return
        except InvalidRequest:
            raise
        except _FALLBACK_ON as exc:
            log.warning("vakyam tts failed before audio, using sarvam fallback (reason=%s)", _reason(exc))
            _dev_log("sarvam-fallback")
            async for chunk in open_source(self._fallback):
                yield chunk
            return
        _dev_log("vakyam")
        try:
            yield first
            async for chunk in primary:
                yield chunk
        finally:
            await primary.aclose()
