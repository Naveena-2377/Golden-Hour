"""Mock voice service enforcing the protocol in docs/v2/05_VOICE_PROTOCOL.md. Owner: M1.

It does not call any provider. Transcripts, observations and audio are fixed synthetic values labelled MOCK.
What it does enforce is the protocol: sequence order, one input turn, one output response, cancellation,
frame limits, and session termination.
"""
from __future__ import annotations

import asyncio
import re
import uuid
from collections.abc import AsyncIterator, Callable, Mapping
from typing import Any

from core_v2.errors import VoiceProtocolError
from core_v2.interfaces import VoiceSession
from core_v2.mocks.services import FIXED_NOW

Wire = dict[str, Any]
_LANGUAGES = {"ta", "tanglish", "en"}
_CLOSE_REASONS = {"client_ended", "idle_timeout", "session_timeout", "cancelled", "error", "server_shutdown"}
_CLIENT_TYPES = {
    "session.start", "context.update", "audio.start", "audio.commit", "text.input",
    "observation.confirm", "response.cancel", "session.end",
}
SILENCE_CHUNK = bytes(3200)  # 100 ms of 16 kHz mono 16-bit silence, labelled MOCK
RESPONSE_CHUNKS = 3


class MockVoiceService:
    def __init__(self, max_frame_bytes: int = 32_000, clock: Callable[[], str] = lambda: FIXED_NOW) -> None:
        self.max_frame_bytes = max_frame_bytes
        self.clock = clock
        self._counter = 0
        self._audio_started: set[str] = set()  # response IDs whose audio.output.start was sent

    # ---- lifecycle -------------------------------------------------------

    async def open_session(self, context: Mapping[str, Any]) -> VoiceSession:
        language = context.get("language")
        incident_id = context.get("incident_id")
        if language not in _LANGUAGES:
            raise VoiceProtocolError(f"unsupported language {language!r}")
        try:
            uuid.UUID(str(incident_id))
        except ValueError as exc:
            raise VoiceProtocolError("incident_id must be a UUID") from exc
        self._counter += 1
        session = VoiceSession(session_id=f"VS-MOCK-{self._counter}", incident_id=str(incident_id), language=language)
        await self._emit(session, "session.ready", {
            "supported_input_formats": ["pcm_s16le"],
            "supported_output_formats": ["pcm_s16le"],
        })
        return session

    async def close_session(self, session: VoiceSession, reason: str = "client_ended") -> None:
        if reason not in _CLOSE_REASONS:
            raise VoiceProtocolError(f"unknown close reason {reason!r}")
        async with session.lock:
            if session.closed:
                return
            for task in list(session.tasks):
                task.cancel()
            session.active_turn_id = None
            session.active_response_id = None
            session.closed = True
            await session.outbound.put(self._envelope(session, "session.closed", {"reason": reason}))
            await session.outbound.put(None)  # sentinel: events() stops after this

    # ---- client events -----------------------------------------------------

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

        if kind == "audio.start":
            if session.active_turn_id is not None:
                raise VoiceProtocolError("an input turn is already open")
            if payload != {"format": "pcm_s16le", "sample_rate_hz": 16000, "channels": 1}:
                raise VoiceProtocolError("unsupported input audio format")
            turn = event.get("turn_id")
            if not isinstance(turn, str) or not turn:
                raise VoiceProtocolError("audio.start needs a turn_id")
            session.active_turn_id = turn
        elif kind == "audio.commit":
            if session.active_turn_id is None or event.get("turn_id") != session.active_turn_id:
                raise VoiceProtocolError("audio.commit does not match the open turn")
            turn = session.active_turn_id
            session.active_turn_id = None
            await self._finish_turn(session, turn, "SYNTHETIC transcript from audio")
        elif kind == "text.input":
            if session.active_turn_id is not None:
                raise VoiceProtocolError("cannot send text while an audio turn is open")
            text = payload.get("text", "")
            if not text or len(text) > 2000:
                raise VoiceProtocolError("text must be 1 to 2000 characters")
            await self._finish_turn(session, str(event.get("turn_id") or f"T-TEXT-{session.expected_client_sequence}"), text)
        elif kind == "response.cancel":
            await self._cancel_response(session, payload.get("response_id"))
        elif kind == "session.end":
            await self.close_session(session, "client_ended")
        elif kind == "context.update":
            revision = event.get("incident_revision")
            if not isinstance(revision, int) or revision < 0:
                raise VoiceProtocolError("context.update needs an integer incident_revision")
            session.incident_revision = revision
        # observation.confirm is accepted. The mock does not store it.

    async def handle_audio(self, session: VoiceSession, audio: bytes) -> None:
        if session.closed:
            raise VoiceProtocolError("session is closed")
        if session.active_turn_id is None:
            raise VoiceProtocolError("binary audio without an open input turn")
        if len(audio) > self.max_frame_bytes:
            raise VoiceProtocolError(f"frame larger than {self.max_frame_bytes} bytes")
        if len(audio) % 2:
            raise VoiceProtocolError("pcm_s16le frames must have an even byte count")
        # The mock discards audio. Transcript and observations arrive at audio.commit.

    # ---- outbound ----------------------------------------------------------

    async def events(self, session: VoiceSession) -> AsyncIterator[Wire | bytes]:
        while True:
            item = await session.outbound.get()
            if item is None:
                return
            yield item

    # ---- internals ---------------------------------------------------------

    def _envelope(self, session: VoiceSession, kind: str, payload: Mapping[str, Any], turn_id: str | None = None) -> Wire:
        envelope = {
            "protocol_version": "2.0",
            "type": kind,
            "session_id": session.session_id,
            "turn_id": turn_id,
            "incident_revision": session.incident_revision,
            "sequence": session.server_sequence,
            "timestamp": self.clock(),
            "payload": dict(payload),
        }
        session.server_sequence += 1
        return envelope

    async def _emit(self, session: VoiceSession, kind: str, payload: Mapping[str, Any], turn_id: str | None = None) -> None:
        async with session.lock:
            await session.outbound.put(self._envelope(session, kind, payload, turn_id))

    async def _finish_turn(self, session: VoiceSession, turn: str, transcript: str) -> None:
        if session.incident_revision is None:
            raise VoiceProtocolError("send context.update with incident_revision before speaking")
        await self._emit(session, "transcript.partial", {"text": transcript[:50]}, turn)
        await self._emit(session, "transcript.final", {"text": transcript}, turn)
        await self._emit(session, "observation.proposed", {
            "patient_id": "P1",
            "observations": [{
                "observation_id": f"O-{turn}",
                "code": "breathing_difficulty",
                "value": True,
                "status": "reported",
                "source": "voice",
                "observed_at": self.clock(),
            }],
        }, turn)
        if session.active_response_id is None:
            response_id = f"R-{session.server_sequence}"
            session.active_response_id = response_id
            task = asyncio.create_task(self._respond(session, response_id, turn))
            session.tasks.add(task)
            task.add_done_callback(session.tasks.discard)

    async def _respond(self, session: VoiceSession, response_id: str, turn: str) -> None:
        if response_id in session.cancelled_responses:
            return
        await self._emit(session, "assistant.text.delta", {"response_id": response_id, "text": "MOCK reviewed acknowledgement"}, turn)
        await self._emit(session, "assistant.text.final", {"response_id": response_id, "text": "MOCK reviewed acknowledgement"}, turn)
        if response_id in session.cancelled_responses:
            return
        self._audio_started.add(response_id)
        await self._emit(session, "audio.output.start", {
            "response_id": response_id, "format": "pcm_s16le", "sample_rate_hz": 16000, "channels": 1,
        }, turn)
        for _ in range(RESPONSE_CHUNKS):
            await asyncio.sleep(0)  # yield so a cancel can arrive between chunks
            if response_id in session.cancelled_responses:
                return  # cancel already sent audio.output.end. Emit nothing more.
            async with session.lock:
                if response_id in session.cancelled_responses:
                    return
                await session.outbound.put(SILENCE_CHUNK)
        async with session.lock:
            if response_id in session.cancelled_responses:
                return
            session.active_response_id = None
            await session.outbound.put(self._envelope(session, "audio.output.end", {"response_id": response_id}, turn))

    async def _cancel_response(self, session: VoiceSession, response_id: Any) -> None:
        if not isinstance(response_id, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", response_id):
            raise VoiceProtocolError("response.cancel needs a valid response_id")
        if response_id in session.cancelled_responses:
            return  # idempotent
        session.cancelled_responses.add(response_id)
        if session.active_response_id == response_id:
            session.active_response_id = None
            if response_id in self._audio_started:  # end only what was started
                await self._emit(session, "audio.output.end", {"response_id": response_id})
