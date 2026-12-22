"""Provider protocols and shared guards for M1-05. Owner: M1.

Three protocols sit behind the voice and assessment services:
- LLMExtractor: transcript text in, validated observation proposals out. It never returns a destination,
  a referral, a diagnosis or free text.
- SpeechToText: streaming PCM 16 kHz mono in, partial and final transcript events out.
- TextToSpeech: text in, mono 16-bit PCM chunks out at the provider's stated output rate
  (24 kHz for Sarvam Bulbul).

Rules every implementation keeps:
- Keys are read from os.environ at call time. No adapter stores a key, and no repr contains one.
- Real adapters refuse to run unless ENABLE_REAL_LLM / ENABLE_REAL_VOICE is true. Otherwise they raise
  ProviderUnavailable, and the manual text path continues.
- Transcripts and source text are untrusted data.
"""
from __future__ import annotations

import os
import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

from core_v2.errors import CoreError, InvalidRequest, ProviderUnavailable

Wire = dict[str, Any]

ENABLE_REAL_LLM_ENV = "ENABLE_REAL_LLM"
ENABLE_REAL_VOICE_ENV = "ENABLE_REAL_VOICE"
_TRUE_VALUES = {"1", "true", "yes", "on"}

PCM_SAMPLE_RATE_HZ = 16_000
PCM_CHANNELS = 1
PCM_BYTES_PER_SAMPLE = 2
MAX_INPUT_FRAME_BYTES = 32_000  # 1 second of input, from docs/v2/05_VOICE_PROTOCOL.md
TTS_CHUNK_BYTES = 3_200  # 100 ms, the protocol size used by core_v2/mocks/voice.py
PROVIDER_TIMEOUT_S = 10.0
TRANSCRIPT_MAX_CHARS = 4_000
TEXT_MAX_CHARS = 2_000
MAX_OBSERVATIONS = 100

LANGUAGES = frozenset({"ta", "tanglish", "en"})
_STABLE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")


class StaleRevision(CoreError):
    """An event carries an incident_revision older than the session's current revision. Not retryable as is."""

    code = "INVALID_REQUEST"


@dataclass(frozen=True)
class TranscriptEvent:
    kind: Literal["partial", "final"]
    text: str
    language: str | None = None


@dataclass(frozen=True)
class ExtractionRequest:
    transcript: str
    language: str
    patient_id: str
    turn_id: str
    incident_revision: int

    def __post_init__(self) -> None:
        if self.language not in LANGUAGES:
            raise InvalidRequest(f"unsupported language {self.language!r}")
        if not _STABLE_ID.match(self.patient_id) or not _STABLE_ID.match(self.turn_id):
            raise InvalidRequest("patient_id and turn_id must be stable identifiers")
        if not isinstance(self.incident_revision, int) or self.incident_revision < 0:
            raise InvalidRequest("incident_revision must be a non-negative integer")
        if len(self.transcript) > TRANSCRIPT_MAX_CHARS:
            raise InvalidRequest("transcript too long")


@dataclass(frozen=True)
class ExtractionResult:
    """Observation proposals. state is always "proposed": nothing is a fact until observation.confirm."""

    observations: tuple[Wire, ...]
    state: Literal["proposed"] = "proposed"
    dropped: int = 0  # model proposals removed for falling outside the controlled vocabulary


@runtime_checkable
class LLMExtractor(Protocol):
    async def extract(self, request: ExtractionRequest) -> ExtractionResult:
        """Return validated observation proposals. Raises ProviderUnavailable (recoverable) on any failure."""


@runtime_checkable
class SpeechToText(Protocol):
    def stream(
        self, audio: AsyncIterator[bytes], *, language: str, idle_timeout_s: float = PROVIDER_TIMEOUT_S
    ) -> AsyncIterator[TranscriptEvent]:
        """Consume PCM 16 kHz mono chunks and yield partial and final transcript events in order.

        Raises RequestTimeout when the audio stalls or the provider stalls for longer than idle_timeout_s.
        """


@runtime_checkable
class TextToSpeech(Protocol):
    def synthesize(self, text: str, *, language: str) -> AsyncIterator[bytes]:
        """Yield mono 16-bit PCM chunks of TTS_CHUNK_BYTES at the provider's stated output rate (the last chunk
        may be shorter). Sarvam Bulbul uses 24 kHz."""


def real_provider_enabled(flag: str) -> bool:
    return os.environ.get(flag, "").strip().lower() in _TRUE_VALUES


def require_real_provider(flag: str, name: str) -> None:
    """Refuse to run a real adapter unless its flag is set. The message never includes a key."""
    if not real_provider_enabled(flag):
        raise ProviderUnavailable(
            f"{name} is disabled. Set {flag}=true in the server environment to enable it. "
            "The manual text path remains available.",
            details={"reason": "provider_disabled", "flag": flag},
        )


def check_revision(session_revision: int | None, event_revision: int | None) -> None:
    """Reject events that are not for the current incident revision.

    Older revisions are stale. Newer revisions than the session knows need a context.update first.
    """
    if session_revision is None:
        raise InvalidRequest("send context.update with incident_revision before observations")
    if event_revision is None:
        raise InvalidRequest("incident_revision is required")
    if event_revision < session_revision:
        raise StaleRevision(
            f"stale incident_revision {event_revision}; current is {session_revision}",
            details={"current_revision": session_revision},
        )
    if event_revision > session_revision:
        raise InvalidRequest("incident_revision is ahead of the session; send context.update first")
