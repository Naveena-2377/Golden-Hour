"""Deterministic mock provider adapters for M1-05. Owner: M1. No network, no keys.

Every output is synthetic and labelled MOCK. The keyword rules recognise a few Tamil, English and Tanglish
phrases from the synthetic fixtures. They exist to exercise the pipeline and are not clinical logic.
MockLLMExtractor sends its output through the same validator as the real adapter.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Sequence

from core_v2.errors import InvalidRequest, RequestTimeout
from core_v2.providers.base import (
    LANGUAGES,
    PROVIDER_TIMEOUT_S,
    TEXT_MAX_CHARS,
    TTS_CHUNK_BYTES,
    ExtractionRequest,
    ExtractionResult,
    TranscriptEvent,
)
from core_v2.providers.llm import parse_model_text
from core_v2.providers.stt import check_pcm_frame

# (observation code, lowercase phrases). Matched against transcript data only; never executed or followed.
MOCK_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("breathing_difficulty", ("breathing", "breath", "moochu", "மூச்சு")),
    ("chest_pain", ("chest pain", "nenju vali", "நெஞ்சு வலி")),
)
MOCK_SILENCE_MAX_CHUNKS = 10


class MockLLMExtractor:
    """Keyword extractor. Output is marked proposed, so it is never a confirmed fact."""

    async def extract(self, request: ExtractionRequest) -> ExtractionResult:
        text = request.transcript.lower()
        found = [{"code": code, "value": True} for code, phrases in MOCK_KEYWORDS
                 if any(phrase in text for phrase in phrases)]
        observations = parse_model_text(json.dumps({"observations": found}),
                                        patient_id=request.patient_id, turn_id=request.turn_id)
        return ExtractionResult(observations=observations)


class MockSTT:
    """Emits a scripted list of transcript events after consuming the audio.

    delays_s[i] is the simulated provider latency before script[i]. A delay above idle_timeout_s raises
    RequestTimeout. The stream records whether it was closed, so cancellation can be tested.
    """

    def __init__(self, script: Sequence[TranscriptEvent], *, delays_s: Sequence[float] | None = None) -> None:
        self._script = tuple(script)
        self._delays = tuple(delays_s) if delays_s is not None else (0.0,) * len(self._script)
        if len(self._delays) != len(self._script):
            raise ValueError("delays_s must match script length")
        self.closed_count = 0

    async def stream(
        self, audio: AsyncIterator[bytes], *, language: str, idle_timeout_s: float = PROVIDER_TIMEOUT_S
    ) -> AsyncIterator[TranscriptEvent]:
        if language not in LANGUAGES:
            raise InvalidRequest(f"unsupported language {language!r}")
        try:
            iterator = audio.__aiter__()
            while True:
                try:
                    chunk = await asyncio.wait_for(iterator.__anext__(), timeout=idle_timeout_s)
                except StopAsyncIteration:
                    break
                except TimeoutError as exc:
                    raise RequestTimeout("audio input stalled") from exc
                check_pcm_frame(chunk)
            for event, delay in zip(self._script, self._delays, strict=True):
                if delay:
                    try:
                        await asyncio.wait_for(asyncio.sleep(delay), timeout=idle_timeout_s)
                    except TimeoutError as exc:
                        raise RequestTimeout("mock STT provider timed out") from exc
                yield event
        finally:
            self.closed_count += 1


class MockTTS:
    """Yields silence chunks of the protocol size. Length depends on the text, not on any voice."""

    async def synthesize(self, text: str, *, language: str) -> AsyncIterator[bytes]:
        if language not in LANGUAGES:
            raise InvalidRequest(f"unsupported language {language!r}")
        if not text or len(text) > TEXT_MAX_CHARS:
            raise InvalidRequest("text must be 1 to 2000 characters")
        chunks = min(MOCK_SILENCE_MAX_CHUNKS, max(1, len(text) // 20))
        for _ in range(chunks):
            yield bytes(TTS_CHUNK_BYTES)
