"""Live voice service for /v2/ws/voice in real mode. Owner: M1.

Implements the VoiceService protocol from core_v2/interfaces.py with the real adapters:
- Sarvam Saaras (SarvamSTT) turns buffered PCM into a final transcript. The REST STT endpoint is not
  streaming, so there are no partial transcripts in this build.
- Anthropic Haiku (AnthropicLLMExtractor) proposes observations from the transcript, inside the controlled
  vocabulary. Every proposal is status "reported" until the user sends observation.confirm.
- Vakyam AI (VakyamTTS, with SarvamTTS as fallback before any audio) speaks a fixed, non-clinical prompt asking the user to review the proposals.

Rules:
- Disabled unless ENABLE_REAL_VOICE=true. open_session then raises ProviderUnavailable (reason
  provider_disabled), and the gateway reports PROVIDER_UNAVAILABLE. The manual text path is unaffected.
- A provider failure is reported as a recoverable, retryable error event. Nothing falls back to mock output.
- Per-session state holds only the transcripts, the proposed observations with their confirmation status,
  the patient id from context.update, and the open audio buffer of the current turn. It holds no care
  profile, triage category, destination or treatment text.
- Provider work runs in background tasks, so handle_event returns quickly and the gateway's provider timeout
  does not cut an in-flight call short.
"""
from __future__ import annotations

import asyncio
import logging
import re
import uuid
from collections import deque
from collections.abc import AsyncIterator, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from core_v2.errors import (
    InvalidRequest,
    ProviderUnavailable,
    RequestTimeout,
    VoiceProtocolError,
)
from core_v2.interfaces import VoiceSession
from core_v2.providers.base import (
    ENABLE_REAL_VOICE_ENV,
    LANGUAGES,
    MAX_INPUT_FRAME_BYTES,
    MAX_OBSERVATIONS,
    PROVIDER_TIMEOUT_S,
    ExtractionRequest,
    LLMExtractor,
    SpeechToText,
    TextToSpeech,
    require_real_provider,
)
from core_v2.providers.llm import AnthropicLLMExtractor, InvalidModelOutput, to_domain_observation
from core_v2.providers.stt import MAX_BUFFER_BYTES, SarvamSTT
from core_v2.providers.tts import TTS_SAMPLE_RATE_HZ
from core_v2.providers.tts_fallback import FallbackTTS

Wire = dict[str, Any]
_LOG = logging.getLogger("golden_hour.voice.live")
_CLIENT_TYPES = frozenset({
    "session.start", "context.update", "audio.start", "audio.commit", "text.input",
    "observation.confirm", "response.cancel", "session.end",
})
_RESPONSE_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
MAX_TRANSCRIPTS = 50

# Fixed prompts. They ask the user to review; they state no clinical content. Tamil and Tanglish text is
# DRAFT and unreviewed by a native speaker, like the vocabulary labels.
ASSISTANT_REVIEW_TEXT = {
    "en": "Please review and confirm the reported observations on screen.",
    "ta": "திரையில் உள்ள பதிவுகளைச் சரிபார்த்து உறுதிப்படுத்தவும்.",
    "tanglish": "Screen-la irukkura pathivugalai paarthu urudhi pannunga.",
}
# Asked when a turn yields no observation, so the bystander is never left in silence. DRAFT, like the above.
ASSISTANT_RETRY_TEXT = {
    "en": "I did not catch a clear observation. Please say it again, or type it.",
    "ta": "தெளிவான தகவல் கிடைக்கவில்லை. மீண்டும் சொல்லுங்கள் அல்லது தட்டச்சு செய்யுங்கள்.",
    "tanglish": "Clear-ah onnum puriyala. Innoru thadava sollunga, illana type pannunga.",
}
_SAFE_REASONS = frozenset({"provider_disabled", "not_configured"})


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def public_message(exc: BaseException) -> str:
    """A message safe for the socket. It names an environment flag at most, never a key or a transcript."""
    if isinstance(exc, InvalidModelOutput):
        return "model output was rejected; continue with the manual path"
    if isinstance(exc, ProviderUnavailable) and exc.details.get("reason") in _SAFE_REASONS:
        return exc.message
    return "voice provider unavailable"


def _frames(pcm: bytes, size: int = MAX_INPUT_FRAME_BYTES) -> AsyncIterator[bytes]:
    async def gen() -> AsyncIterator[bytes]:
        for index in range(0, len(pcm), size):
            yield pcm[index:index + size]

    return gen()


def _single_patient_id(incident: Any) -> str | None:
    """The patient a voice turn is attributed to. Only unambiguous: exactly one patient in the incident."""
    patients = incident.get("patients") if isinstance(incident, Mapping) else None
    ids = [p.get("patient_id") for p in patients or [] if isinstance(p, Mapping)]
    if len(ids) == 1 and isinstance(ids[0], str):
        return ids[0]
    return None


@dataclass
class _Conversation:
    """The only per-session state beyond the VoiceSession. Bounded, and removed when the session closes."""

    patient_id: str | None = None
    transcripts: deque[str] = field(default_factory=lambda: deque(maxlen=MAX_TRANSCRIPTS))
    proposed: dict[str, Wire] = field(default_factory=dict)  # observation_id -> wire item
    turn_id: str | None = None
    turn_pcm: bytearray = field(default_factory=bytearray)  # open input turn only; cleared at commit
    audio_started: set[str] = field(default_factory=set)


class LiveVoiceService:
    """VoiceService backed by Sarvam STT/TTS and the Anthropic extractor. See the module docstring."""

    def __init__(
        self,
        *,
        llm: LLMExtractor | None = None,
        stt: SpeechToText | None = None,
        tts: TextToSpeech | None = None,
        clock: Callable[[], str] = _utc_now,
        provider_timeout_s: float = PROVIDER_TIMEOUT_S,
    ) -> None:
        self._llm: LLMExtractor = llm or AnthropicLLMExtractor(timeout_s=provider_timeout_s)
        self._stt: SpeechToText = stt or SarvamSTT(timeout_s=provider_timeout_s)
        self._tts: TextToSpeech = tts or FallbackTTS(timeout_s=provider_timeout_s)
        self._clock = clock
        self._provider_timeout_s = provider_timeout_s
        self._counter = 0
        self._conversations: dict[str, _Conversation] = {}

    def __repr__(self) -> str:
        return f"LiveVoiceService(timeout_s={self._provider_timeout_s})"

    # ---- lifecycle -------------------------------------------------------

    async def open_session(self, context: Mapping[str, Any]) -> VoiceSession:
        require_real_provider(ENABLE_REAL_VOICE_ENV, "Voice")
        language = context.get("language")
        incident_id = context.get("incident_id")
        if language not in LANGUAGES:
            raise VoiceProtocolError(f"unsupported language {language!r}")
        try:
            uuid.UUID(str(incident_id))
        except ValueError as exc:
            raise VoiceProtocolError("incident_id must be a UUID") from exc
        self._counter += 1
        session = VoiceSession(session_id=f"VS-{uuid.uuid4().hex[:16]}", incident_id=str(incident_id),
                               language=language)
        self._conversations[session.session_id] = _Conversation()
        await self._emit(session, "session.ready", {
            "supported_input_formats": ["pcm_s16le"],
            "supported_output_formats": ["pcm_s16le"],
        })
        return session

    async def close_session(self, session: VoiceSession, reason: str = "client_ended") -> None:
        async with session.lock:
            if session.closed:
                return
            for task in list(session.tasks):
                task.cancel()
            session.active_turn_id = None
            session.active_response_id = None
            session.closed = True
            self._conversations.pop(session.session_id, None)
            await session.outbound.put(self._envelope(session, "session.closed", {"reason": reason}))
            await session.outbound.put(None)

    # ---- client events ---------------------------------------------------

    async def handle_event(self, session: VoiceSession, event: Mapping[str, Any]) -> None:
        if session.closed:
            raise VoiceProtocolError("session is closed")
        if event.get("protocol_version") != "2.0":
            raise VoiceProtocolError("unsupported protocol_version")
        if event.get("sequence") != session.expected_client_sequence:
            raise VoiceProtocolError(
                f"sequence gap: expected {session.expected_client_sequence}, got {event.get('sequence')!r}")
        session.expected_client_sequence += 1
        kind = event.get("type")
        if kind not in _CLIENT_TYPES:
            raise VoiceProtocolError(f"not a client event: {kind!r}")
        payload = event.get("payload", {})
        conv = self._conversations.get(session.session_id)
        if conv is None:
            raise VoiceProtocolError("session state is gone")

        if kind == "audio.start":
            if session.active_turn_id is not None:
                raise VoiceProtocolError("an input turn is already open")
            if payload != {"format": "pcm_s16le", "sample_rate_hz": 16000, "channels": 1}:
                raise VoiceProtocolError("unsupported input audio format")
            turn = event.get("turn_id")
            if not isinstance(turn, str) or not turn:
                raise VoiceProtocolError("audio.start needs a turn_id")
            session.active_turn_id = turn
            conv.turn_id = turn
            conv.turn_pcm = bytearray()
        elif kind == "audio.commit":
            if session.active_turn_id is None or event.get("turn_id") != session.active_turn_id:
                raise VoiceProtocolError("audio.commit does not match the open turn")
            turn = session.active_turn_id
            pcm = bytes(conv.turn_pcm)
            session.active_turn_id = None
            conv.turn_pcm = bytearray()
            self._require_revision(session)
            self._spawn(session, self._transcribe_turn(session, turn, pcm))
        elif kind == "text.input":
            if session.active_turn_id is not None:
                raise VoiceProtocolError("cannot send text while an audio turn is open")
            text = payload.get("text", "")
            if not isinstance(text, str) or not text or len(text) > 2000:
                raise VoiceProtocolError("text must be 1 to 2000 characters")
            self._require_revision(session)
            turn = str(event.get("turn_id") or f"T-TEXT-{session.expected_client_sequence}")
            self._spawn(session, self._respond_to_transcript(session, turn, text))
        elif kind == "response.cancel":
            await self._cancel_response(session, payload.get("response_id"))
        elif kind == "session.end":
            await self.close_session(session, "client_ended")
        elif kind == "context.update":
            revision = event.get("incident_revision")
            if not isinstance(revision, int) or revision < 0:
                raise VoiceProtocolError("context.update needs an integer incident_revision")
            session.incident_revision = revision
            conv.patient_id = _single_patient_id(payload.get("incident"))
        elif kind == "observation.confirm":
            await self._confirm(session, conv, payload)

    async def handle_audio(self, session: VoiceSession, audio: bytes) -> None:
        if session.closed:
            raise VoiceProtocolError("session is closed")
        if session.active_turn_id is None:
            raise VoiceProtocolError("binary audio without an open input turn")
        if len(audio) > MAX_INPUT_FRAME_BYTES:
            raise VoiceProtocolError(f"frame larger than {MAX_INPUT_FRAME_BYTES} bytes")
        if len(audio) % 2:
            raise VoiceProtocolError("pcm_s16le frames must have an even byte count")
        conv = self._conversations.get(session.session_id)
        if conv is None:
            raise VoiceProtocolError("session state is gone")
        if len(conv.turn_pcm) + len(audio) > MAX_BUFFER_BYTES:
            raise VoiceProtocolError("turn longer than 30 seconds")
        conv.turn_pcm.extend(audio)

    # ---- outbound --------------------------------------------------------

    async def events(self, session: VoiceSession) -> AsyncIterator[Wire | bytes]:
        while True:
            item = await session.outbound.get()
            if item is None:
                return
            yield item

    # ---- provider work (background) ---------------------------------------

    async def _transcribe_turn(self, session: VoiceSession, turn: str, pcm: bytes) -> None:
        transcript = ""
        try:
            async for event in self._stt.stream(_frames(pcm), language=session.language,
                                                idle_timeout_s=self._provider_timeout_s):
                if event.kind == "final":
                    transcript = event.text
        except Exception as exc:  # noqa: BLE001 - every provider failure becomes an error event
            await self._report_failure(session, turn, exc, stage="speech-to-text")
            return
        await self._respond_to_transcript(session, turn, transcript, already_final=True)

    async def _respond_to_transcript(self, session: VoiceSession, turn: str, transcript: str,
                                     *, already_final: bool = False) -> None:
        conv = self._conversations.get(session.session_id)
        if conv is None or session.closed:
            return
        conv.transcripts.append(transcript[:4000])
        await self._emit(session, "transcript.final", {"text": transcript[:4000]}, turn)
        if not transcript.strip():
            return
        if conv.patient_id is None:
            await self._emit_error(session, turn, INVALID_REQUEST,
                                   "a voice turn needs exactly one patient in the incident; "
                                   "use the manual path to select one", retryable=False)
            return
        try:
            request = ExtractionRequest(transcript=transcript[:4000], language=session.language,
                                        patient_id=conv.patient_id, turn_id=turn,
                                        incident_revision=session.incident_revision or 0)
            result = await self._llm.extract(request)
        except InvalidRequest as exc:
            await self._emit_error(session, turn, INVALID_REQUEST, exc.message, retryable=False)
            return
        except Exception as exc:  # noqa: BLE001
            await self._report_failure(session, turn, exc, stage="observation extraction")
            return
        if result.dropped:
            _LOG.info("voice proposals outside vocabulary dropped count=%s", result.dropped)
        if not result.observations:
            await self._speak(session, turn, ASSISTANT_RETRY_TEXT.get(session.language, ASSISTANT_RETRY_TEXT["en"]))
            return
        room = MAX_OBSERVATIONS - len(conv.proposed)
        stamp = self._clock()
        fresh = [to_domain_observation(obs, stamp) for obs in list(result.observations)[:max(room, 0)]]
        for obs in fresh:
            conv.proposed[obs["observation_id"]] = dict(obs)
        if fresh:
            await self._emit(session, "observation.proposed", {"patient_id": conv.patient_id, "observations": fresh},
                             turn)
        await self._speak(session, turn, ASSISTANT_REVIEW_TEXT.get(session.language, ASSISTANT_REVIEW_TEXT["en"]))

    async def _speak(self, session: VoiceSession, turn: str, text: str) -> None:
        conv = self._conversations.get(session.session_id)
        if conv is None or session.closed:
            return
        response_id = f"R-{turn}"[:128]
        if not _RESPONSE_ID.match(response_id):
            return
        session.active_response_id = response_id
        if response_id in session.cancelled_responses:
            return
        await self._emit(session, "assistant.text.delta", {"response_id": response_id, "text": text}, turn)
        await self._emit(session, "assistant.text.final", {"response_id": response_id, "text": text}, turn)
        audio = self._tts.synthesize(text, language=session.language)
        try:
            first = await audio.__anext__()
        except StopAsyncIteration:
            first = None
        except Exception as exc:  # noqa: BLE001
            session.active_response_id = None
            await self._report_failure(session, turn, exc, stage="text-to-speech")
            return
        if first is None or response_id in session.cancelled_responses:
            session.active_response_id = None
            return
        conv.audio_started.add(response_id)
        await self._emit(session, "audio.output.start", {
            "response_id": response_id, "format": "pcm_s16le", "sample_rate_hz": TTS_SAMPLE_RATE_HZ, "channels": 1,
        }, turn)
        await self._put_audio(session, first, response_id)
        try:
            async for chunk in audio:
                if response_id in session.cancelled_responses:
                    return
                await self._put_audio(session, chunk, response_id)
        except Exception as exc:  # noqa: BLE001 - the stream ends early; close the response cleanly
            _LOG.warning("voice tts stream failed type=%s", type(exc).__name__)
        if response_id in session.cancelled_responses:
            return
        session.active_response_id = None
        await self._emit(session, "audio.output.end", {"response_id": response_id}, turn)

    async def _put_audio(self, session: VoiceSession, chunk: bytes, response_id: str) -> None:
        async with session.lock:
            if response_id in session.cancelled_responses:
                return
            await session.outbound.put(chunk)

    async def _confirm(self, session: VoiceSession, conv: _Conversation, payload: Mapping[str, Any]) -> None:
        """observation.confirm: the user confirms proposals made in this session. Values must match."""
        items = payload.get("observations") or []
        confirmed: list[Wire] = []
        for item in items:
            if not isinstance(item, Mapping):
                continue
            current = conv.proposed.get(item.get("observation_id"))
            if current is None or current["code"] != item.get("code") or current["value"] != item.get("value"):
                continue
            current["status"] = "confirmed"
            confirmed.append(dict(current))
        if confirmed:
            await self._emit(session, "observation.updated",
                             {"patient_id": payload.get("patient_id"), "observations": confirmed}, conv.turn_id)

    async def _cancel_response(self, session: VoiceSession, response_id: Any) -> None:
        if not isinstance(response_id, str) or not _RESPONSE_ID.match(response_id):
            raise VoiceProtocolError("response.cancel needs a valid response_id")
        if response_id in session.cancelled_responses:
            return
        session.cancelled_responses.add(response_id)
        conv = self._conversations.get(session.session_id)
        if session.active_response_id == response_id:
            session.active_response_id = None
            if conv is not None and response_id in conv.audio_started:
                await self._emit(session, "audio.output.end", {"response_id": response_id})

    # ---- helpers ---------------------------------------------------------

    def _require_revision(self, session: VoiceSession) -> None:
        if session.incident_revision is None:
            raise VoiceProtocolError("send context.update with incident_revision before speaking")

    def _spawn(self, session: VoiceSession, coro: Any) -> None:
        task = asyncio.create_task(self._guard(session, coro))
        session.tasks.add(task)
        task.add_done_callback(session.tasks.discard)

    async def _guard(self, session: VoiceSession, coro: Any) -> None:
        try:
            await coro
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a background failure must not kill the session silently
            _LOG.warning("voice background task failed type=%s", type(exc).__name__)
            await self._emit_error(session, None, "INTERNAL_ERROR", "voice processing failed; retry",
                                   retryable=True)

    async def _report_failure(self, session: VoiceSession, turn: str | None, exc: BaseException, *,
                              stage: str) -> None:
        _LOG.warning("voice %s failed session_id=%s type=%s", stage, session.session_id, type(exc).__name__)
        if isinstance(exc, InvalidRequest):
            code, retryable = INVALID_REQUEST, False
        else:
            # Timeouts and provider failures share one typed, retryable code, as on the gateway's own timeout.
            code, retryable = PROVIDER_UNAVAILABLE, True
        if isinstance(exc, RequestTimeout):
            message = f"{stage} timed out"
        else:
            message = f"{stage}: {public_message(exc)}"
        await self._emit_error(session, turn, code, message, retryable=retryable)

    async def _emit_error(self, session: VoiceSession, turn: str | None, code: str, message: str, *,
                          retryable: bool, recoverable: bool = True) -> None:
        async with session.lock:
            envelope = self._envelope(session, "error", {
                "error": {"code": code, "message": message[:300], "retryable": retryable,
                          "request_id": uuid.uuid4().hex},
                "recoverable": recoverable,
            }, turn)
            await session.outbound.put(envelope)

    def _envelope(self, session: VoiceSession, kind: str, payload: Mapping[str, Any], turn_id: str | None = None) -> Wire:
        envelope = {
            "protocol_version": "2.0",
            "type": kind,
            "session_id": session.session_id,
            "turn_id": turn_id,
            "incident_revision": session.incident_revision,
            "sequence": session.server_sequence,
            "timestamp": self._clock(),
            "payload": dict(payload),
        }
        session.server_sequence += 1
        return envelope

    async def _emit(self, session: VoiceSession, kind: str, payload: Mapping[str, Any], turn_id: str | None = None) -> None:
        async with session.lock:
            await session.outbound.put(self._envelope(session, kind, payload, turn_id))


INVALID_REQUEST = "INVALID_REQUEST"
PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
