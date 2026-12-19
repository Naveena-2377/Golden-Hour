"""Tests for the voice WebSocket gateway at /v2/ws/voice (M2-04). Owner: M2.

Run:  PYTHONPATH=. pytest tests/api_v2/test_voice_gateway.py -q -p no:cacheprovider
Drives the real gateway through Starlette's WebSocket test client, with the mock voice service
or small test doubles that subclass it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.v2.voice_gateway import (
    _Outbox,
    get_voice_service_for_ws,
    is_valid_event,
    voice_router,
)
from core_v2.interfaces import VoiceService, VoiceSession
from core_v2.mocks.voice import SILENCE_CHUNK, MockVoiceService

PATH = "/v2/ws/voice"
ROOT = Path(__file__).resolve().parents[2]
INCIDENT = json.loads((ROOT / "contracts" / "v2" / "fixtures" / "incident.synthetic.json").read_text("utf-8"))
INCIDENT_ID = INCIDENT["incident_id"]
REVISION = INCIDENT["revision"]
AUDIO_FORMAT = {"format": "pcm_s16le", "sample_rate_hz": 16000, "channels": 1}


@dataclass
class _Close:
    code: int | None


class _Conn:
    """Thin client over the test websocket: stamps client sequence numbers and validates server events."""

    def __init__(self, ws: Any) -> None:
        self.ws = ws
        self.seq = 0
        self.session_id: str | None = None
        self.seen: list[dict] = []

    def envelope(self, kind: str, payload: dict | None = None, *, turn_id: str | None = None,
                 revision: int | None = REVISION, sequence: int | None = None) -> dict:
        return {
            "protocol_version": "2.0",
            "type": kind,
            "session_id": self.session_id,
            "turn_id": turn_id,
            "incident_revision": revision,
            "sequence": self.seq if sequence is None else sequence,
            "timestamp": "2026-12-19T10:00:00Z",
            "payload": payload if payload is not None else {},
        }

    def send(self, kind: str, payload: dict | None = None, *, turn_id: str | None = None,
             revision: int | None = REVISION) -> None:
        self.ws.send_json(self.envelope(kind, payload, turn_id=turn_id, revision=revision))
        self.seq += 1

    def recv(self) -> dict | bytes | _Close:
        message = self.ws.receive()
        if message["type"] == "websocket.close":
            return _Close(message.get("code"))
        if message.get("bytes") is not None:
            return message["bytes"]
        event = json.loads(message["text"])
        assert is_valid_event(event), event
        self.seen.append(event)
        return event

    def until(self, kind: str) -> list:
        items: list = []
        while True:
            item = self.recv()
            items.append(item)
            if isinstance(item, dict) and item["type"] == kind:
                return items
            assert not isinstance(item, _Close), f"socket closed before {kind}"


def _label(item: Any) -> str:
    if isinstance(item, bytes):
        return "BYTES"
    if isinstance(item, _Close):
        return "CLOSE"
    return item["type"]


def _labels(items: list) -> list[str]:
    return [_label(item) for item in items]


class _Finished:
    """ASGI middleware: sets app.state.finished when a websocket handler has returned (for the test harness)."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "websocket":
            await self.app(scope, receive, send)
            return
        finished = threading.Event()
        scope["app"].state.finished = finished
        try:
            await self.app(scope, receive, send)
        finally:
            finished.set()


class _Socket:
    """Context manager over Starlette's WebSocket test session with a graceful teardown.

    Starlette's session exit sends websocket.disconnect and cancels the app task immediately. When the test
    leaves the socket open, a loaded machine can cancel the gateway mid-teardown, and the test then fails with
    CancelledError at exit (a race, not a protocol result). Here the disconnect is sent first, the test waits
    until the gateway handler has returned, and only then does the session exit. The assertions are unchanged.
    """

    def __init__(self, client: TestClient, path: str) -> None:
        self._client = client
        self._session = client.websocket_connect(path)

    def __enter__(self) -> Any:
        return self._session.__enter__()

    def __exit__(self, *exc: object) -> bool | None:
        try:
            self._session.close(1000)  # a no-op when the gateway already closed the socket
        except Exception as error:  # noqa: BLE001 - the receive side may already be gone
            logging.getLogger(__name__).debug("websocket disconnect not sent type=%s", type(error).__name__)
        finished = getattr(self._client.app.state, "finished", None)
        if finished is not None:
            finished.wait(timeout=10.0)
        return self._session.__exit__(*exc)


class _GracefulClient:
    def __init__(self, client: TestClient) -> None:
        self._client = client

    def websocket_connect(self, path: str) -> _Socket:
        return _Socket(self._client, path)


def _client(service: VoiceService) -> _GracefulClient:
    app = FastAPI()
    app.include_router(voice_router)
    app.dependency_overrides[get_voice_service_for_ws] = lambda: service
    app.add_middleware(_Finished)
    return _GracefulClient(TestClient(app))


def _open(ws: Any) -> _Conn:
    conn = _Conn(ws)
    ws.send_json(conn.envelope("session.start", {"language": "tanglish", "incident_id": INCIDENT_ID},
                               revision=None))
    conn.seq = 1
    ready = conn.recv()
    assert isinstance(ready, dict) and ready["type"] == "session.ready"
    conn.session_id = ready["session_id"]
    return conn


def _context(conn: _Conn) -> None:
    conn.send("context.update", {"incident": INCIDENT})


def _audio_turn(conn: _Conn, turn_id: str, frames: list[bytes]) -> None:
    conn.send("audio.start", dict(AUDIO_FORMAT), turn_id=turn_id)
    for frame in frames:
        conn.ws.send_bytes(frame)
    conn.send("audio.commit", {}, turn_id=turn_id)


def _assert_error(item: Any, *, code: str, recoverable: bool) -> None:
    assert isinstance(item, dict) and item["type"] == "error", item
    assert item["payload"]["error"]["code"] == code
    assert item["payload"]["recoverable"] is recoverable


class _GatedVoice(MockVoiceService):
    """Mock whose response output waits for the test, so a cancel can land at a known point.

    The responder emits at most `allowed` chunks, then holds until the test changes the value.
    `audio_open=False` holds it before audio.output.start. Wall-clock pacing is not used: sleeps
    were not reliable inside the test client, and gating makes the cancel point deterministic.
    """

    def __init__(self, *, chunks: int = 40, allowed: int = 0, audio_open: bool = True) -> None:
        super().__init__()
        self.chunks = chunks
        self.allowed = allowed
        self.audio_open = audio_open

    async def _respond(self, session: VoiceSession, response_id: str, turn: str) -> None:
        if response_id in session.cancelled_responses:
            return
        await self._emit(session, "assistant.text.delta", {"response_id": response_id, "text": "MOCK gated"}, turn)
        await self._emit(session, "assistant.text.final", {"response_id": response_id, "text": "MOCK gated"}, turn)
        while not self.audio_open:
            if response_id in session.cancelled_responses:
                return
            await asyncio.sleep(0)
        if response_id in session.cancelled_responses:
            return
        self._audio_started.add(response_id)
        await self._emit(session, "audio.output.start", {
            "response_id": response_id, "format": "pcm_s16le", "sample_rate_hz": 16000, "channels": 1,
        }, turn)
        for sent in range(self.chunks):
            while sent >= self.allowed:
                if response_id in session.cancelled_responses:
                    return
                await asyncio.sleep(0)
            async with session.lock:
                if response_id in session.cancelled_responses:
                    return
                await session.outbound.put(SILENCE_CHUNK)
        async with session.lock:
            if response_id in session.cancelled_responses:
                return
            session.active_response_id = None
            await session.outbound.put(self._envelope(session, "audio.output.end", {"response_id": response_id}, turn))


class _SpyVoice(MockVoiceService):
    def __init__(self) -> None:
        super().__init__()
        self.close_reasons: list[str] = []

    async def close_session(self, session: VoiceSession, reason: str = "client_ended") -> None:
        self.close_reasons.append(reason)
        await super().close_session(session, reason)


class _HangingCommitVoice(MockVoiceService):
    """The first transcript pass never returns, so the provider timeout fires."""

    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    async def _finish_turn(self, session: VoiceSession, turn: str, transcript: str) -> None:
        self.calls += 1
        if self.calls == 1:
            await asyncio.sleep(3600)
        await super()._finish_turn(session, turn, transcript)


# ---- happy path and ordering ----------------------------------------------------


def test_happy_path_is_ordered_valid_and_closes_cleanly(monkeypatch):
    monkeypatch.delenv("VOICE_IDLE_TIMEOUT_SECONDS", raising=False)
    with _client(MockVoiceService()).websocket_connect(PATH) as ws:
        conn = _open(ws)
        _context(conn)
        _audio_turn(conn, "T-1", [bytes(32_000), bytes(3200)])
        items = conn.until("audio.output.end")
        conn.send("session.end")
        closing = conn.until("session.closed")
        close = conn.recv()

    assert _labels(items) == [
        "transcript.partial", "transcript.final", "observation.proposed",
        "assistant.text.delta", "assistant.text.final", "audio.output.start",
        "BYTES", "BYTES", "BYTES", "audio.output.end",
    ]
    assert all(len(chunk) == len(SILENCE_CHUNK) for chunk in items if isinstance(chunk, bytes))
    partial, final = items[0], items[1]
    assert partial["payload"]["text"] and final["payload"]["text"].startswith(partial["payload"]["text"])
    proposed = items[2]["payload"]["observations"]
    assert proposed and all(obs["status"] == "reported" for obs in proposed)
    assert _labels(closing) == ["session.closed"]
    assert closing[-1]["payload"]["reason"] == "client_ended"
    assert isinstance(close, _Close) and close.code == 1000
    assert [event["sequence"] for event in conn.seen] == list(range(len(conn.seen)))


def test_partial_then_final_transcript_for_a_text_turn_in_order():
    text = "a" * 50 + "b" * 30
    with _client(MockVoiceService()).websocket_connect(PATH) as ws:
        conn = _open(ws)
        _context(conn)
        conn.send("text.input", {"text": text}, turn_id="T-9")
        items = conn.until("transcript.final")
    partial, final = items[0], items[1]
    assert _labels(items[:2]) == ["transcript.partial", "transcript.final"]
    assert partial["payload"]["text"] == text[:50]
    assert final["payload"]["text"] == text


# ---- handshake --------------------------------------------------------------------


def test_unknown_protocol_version_is_rejected_with_error_and_policy_close():
    with _client(MockVoiceService()).websocket_connect(PATH) as ws:
        conn = _Conn(ws)
        ws.send_json({
            "protocol_version": "1.0", "type": "session.start", "session_id": None, "turn_id": None,
            "incident_revision": None, "sequence": 0, "timestamp": "2026-12-19T10:00:00Z",
            "payload": {"language": "en", "incident_id": INCIDENT_ID},
        })
        error = conn.recv()
        close = conn.recv()
    _assert_error(error, code="INVALID_REQUEST", recoverable=False)
    assert isinstance(close, _Close) and close.code == 1008


def test_first_message_must_be_session_start():
    with _client(MockVoiceService()).websocket_connect(PATH) as ws:
        conn = _Conn(ws)
        ws.send_json(conn.envelope("context.update", {"incident": INCIDENT}, revision=REVISION))
        error = conn.recv()
        close = conn.recv()
    _assert_error(error, code="INVALID_REQUEST", recoverable=False)
    assert isinstance(close, _Close) and close.code == 1002


# ---- sequence and framing -----------------------------------------------------------


def test_sequence_gap_is_a_fatal_protocol_error():
    with _client(MockVoiceService()).websocket_connect(PATH) as ws:
        conn = _open(ws)
        _context(conn)
        ws.send_json(conn.envelope("context.update", {"incident": INCIDENT}, sequence=conn.seq + 3))
        error = conn.recv()
        closed = conn.recv()
        close = conn.recv()
    _assert_error(error, code="INVALID_REQUEST", recoverable=False)
    assert closed["type"] == "session.closed" and closed["payload"]["reason"] == "error"
    assert isinstance(close, _Close) and close.code == 1002


def test_oversized_binary_frame_is_rejected_and_session_stays_open():
    with _client(MockVoiceService()).websocket_connect(PATH) as ws:
        conn = _open(ws)
        _context(conn)
        conn.send("audio.start", dict(AUDIO_FORMAT), turn_id="T-1")
        ws.send_bytes(bytes(32_000))  # exactly the limit: accepted
        ws.send_bytes(bytes(32_002))  # over the limit: rejected
        conn.send("audio.commit", {}, turn_id="T-1")
        items = conn.until("audio.output.end")
        conn.send("session.end")
        conn.until("session.closed")
    _assert_error(items[0], code="INVALID_REQUEST", recoverable=True)
    assert "BYTES" in _labels(items)


def test_odd_length_binary_frame_is_rejected_and_session_stays_open():
    with _client(MockVoiceService()).websocket_connect(PATH) as ws:
        conn = _open(ws)
        _context(conn)
        conn.send("audio.start", dict(AUDIO_FORMAT), turn_id="T-1")
        ws.send_bytes(bytes(3))
        error = conn.recv()
        conn.send("session.end")
        closing = conn.until("session.closed")
    _assert_error(error, code="INVALID_REQUEST", recoverable=True)
    assert closing[-1]["payload"]["reason"] == "client_ended"


def test_binary_frame_without_open_turn_is_rejected_recoverably():
    with _client(MockVoiceService()).websocket_connect(PATH) as ws:
        conn = _open(ws)
        _context(conn)
        ws.send_bytes(bytes(3200))
        error = conn.recv()
        conn.send("session.end")
        conn.until("session.closed")
    _assert_error(error, code="INVALID_REQUEST", recoverable=True)


def test_second_audio_start_while_turn_open_is_rejected_and_turn_can_still_commit():
    with _client(MockVoiceService()).websocket_connect(PATH) as ws:
        conn = _open(ws)
        _context(conn)
        conn.send("audio.start", dict(AUDIO_FORMAT), turn_id="T-1")
        conn.send("audio.start", dict(AUDIO_FORMAT), turn_id="T-2")
        error = conn.recv()
        conn.send("audio.commit", {}, turn_id="T-1")
        items = conn.until("audio.output.end")
    _assert_error(error, code="INVALID_REQUEST", recoverable=True)
    assert "transcript.final" in _labels(items)


def test_text_over_2000_characters_is_rejected_and_session_continues():
    with _client(MockVoiceService()).websocket_connect(PATH) as ws:
        conn = _open(ws)
        _context(conn)
        conn.send("text.input", {"text": "a" * 2001}, turn_id="T-1")
        error = conn.recv()
        conn.send("text.input", {"text": "ok"}, turn_id="T-2")
        items = conn.until("transcript.final")
    _assert_error(error, code="INVALID_REQUEST", recoverable=True)
    assert items[-1]["payload"]["text"] == "ok"


# ---- cancellation -------------------------------------------------------------------


def test_cancel_mid_stream_discards_later_output_and_ends_started_audio():
    service = _GatedVoice(chunks=40, allowed=3)  # three chunks reach the client, then the responder holds
    with _client(service).websocket_connect(PATH) as ws:
        conn = _open(ws)
        _context(conn)
        conn.send("text.input", {"text": "hello"}, turn_id="T-1")
        response_id = conn.until("assistant.text.delta")[-1]["payload"]["response_id"]
        conn.until("audio.output.start")
        played = [conn.recv() for _ in range(3)]
        conn.send("response.cancel", {"response_id": response_id})
        after = conn.until("audio.output.end")
        conn.send("session.end")
        tail = conn.until("session.closed")

    assert all(isinstance(chunk, bytes) for chunk in played)
    assert not any(isinstance(item, bytes) for item in after), "no audio for a cancelled response after cancel"
    ends = [item for item in after if isinstance(item, dict) and item["type"] == "audio.output.end"]
    assert len(ends) == 1 and ends[0]["payload"]["response_id"] == response_id
    assert _labels(tail) == ["session.closed"]


def test_cancel_before_audio_started_emits_no_audio_output_end():
    service = _GatedVoice(audio_open=False)
    with _client(service).websocket_connect(PATH) as ws:
        conn = _open(ws)
        _context(conn)
        conn.send("text.input", {"text": "hello"}, turn_id="T-1")
        response_id = conn.until("assistant.text.final")[-1]["payload"]["response_id"]
        conn.send("response.cancel", {"response_id": response_id})
        conn.send("session.end")
        items = conn.until("session.closed")
    labels = _labels(items)
    assert "audio.output.start" not in labels
    assert "audio.output.end" not in labels
    assert "BYTES" not in labels


# ---- timeouts -----------------------------------------------------------------------


def test_idle_timeout_sends_session_closed_then_closes(monkeypatch):
    monkeypatch.setenv("VOICE_IDLE_TIMEOUT_SECONDS", "1.0")  # wall clock; generous so load cannot fire it early
    with _client(MockVoiceService()).websocket_connect(PATH) as ws:
        conn = _open(ws)
        closed = conn.recv()
        close = conn.recv()
    assert closed["type"] == "session.closed" and closed["payload"]["reason"] == "idle_timeout"
    assert isinstance(close, _Close) and close.code == 1000


def test_session_maximum_closes_an_idle_session_with_session_timeout(monkeypatch):
    monkeypatch.setenv("VOICE_IDLE_TIMEOUT_SECONDS", "60")
    monkeypatch.setenv("VOICE_MAX_SESSION_SECONDS", "1.0")
    with _client(MockVoiceService()).websocket_connect(PATH) as ws:
        conn = _open(ws)
        closed = conn.recv()
        close = conn.recv()
    assert closed["type"] == "session.closed" and closed["payload"]["reason"] == "session_timeout"
    assert isinstance(close, _Close) and close.code == 1000


def test_provider_timeout_is_retryable_and_text_fallback_still_works(monkeypatch):
    monkeypatch.setenv("VOICE_PROVIDER_TIMEOUT_SECONDS", "1.0")  # only the hanging call should reach it
    with _client(_HangingCommitVoice()).websocket_connect(PATH) as ws:
        conn = _open(ws)
        _context(conn)
        _audio_turn(conn, "T-1", [bytes(3200)])
        error = conn.recv()
        conn.send("text.input", {"text": "manual fallback"}, turn_id="T-2")
        items = conn.until("transcript.final")
        conn.send("session.end")
        conn.until("session.closed")
    assert error["type"] == "error"
    assert error["payload"]["error"]["code"] == "PROVIDER_UNAVAILABLE"
    assert error["payload"]["error"]["retryable"] is True
    assert error["payload"]["recoverable"] is True
    assert items[-1]["payload"]["text"] == "manual fallback"


# ---- cleanup and reconnect --------------------------------------------------------------


def test_disconnect_calls_close_session_and_reconnect_starts_clean():
    service = _SpyVoice()
    client = _client(service)
    with client.websocket_connect(PATH) as ws:
        conn = _open(ws)
        _context(conn)
        _audio_turn(conn, "T-1", [bytes(3200)])
        conn.until("audio.output.end")
        first_session = conn.session_id
    assert service.close_reasons == ["client_ended"]

    with client.websocket_connect(PATH) as ws:
        fresh = _Conn(ws)
        ws.send_json(fresh.envelope("session.start", {"language": "en", "incident_id": INCIDENT_ID},
                                    revision=None))
        fresh.seq = 1
        ready = fresh.recv()
        fresh.session_id = ready["session_id"]
        fresh.send("session.end")
        replayed = fresh.until("session.closed")
    assert ready["type"] == "session.ready" and ready["sequence"] == 0
    assert ready["session_id"] != first_session
    assert _labels(replayed) == ["session.closed"], "no audio or events may replay on a new session"


def test_outbox_never_drops_json_and_drops_oldest_audio_first():
    async def scenario() -> None:
        box = _Outbox(3)
        await box.put({"type": "a"}, None)
        await box.put(b"1", "R")
        await box.put(b"2", "R")
        assert await box.put({"type": "b"}, None) is True  # full: oldest audio (b"1") goes
        assert await box.put({"type": "c"}, None) is True  # full: next oldest audio (b"2") goes
        with pytest.raises(TimeoutError):  # full of JSON: the producer waits, nothing is dropped
            await asyncio.wait_for(box.put({"type": "d"}, None), 0.05)
        kept = [await box.get() for _ in range(3)]
        assert [item for item, _tag in kept] == [{"type": "a"}, {"type": "b"}, {"type": "c"}]
        assert box.dropped_audio == 2

    asyncio.run(scenario())


# ---- privacy --------------------------------------------------------------------------


def test_logs_never_contain_transcript_or_patient_text(caplog):
    caplog.set_level(logging.DEBUG, logger="golden_hour.voice")
    private = "PRIVATE-PATIENT-NOTE chest pain 45 years"
    with _client(MockVoiceService()).websocket_connect(PATH) as ws:
        conn = _open(ws)
        _context(conn)
        conn.send("text.input", {"text": private}, turn_id="T-1")
        conn.until("audio.output.end")
        _audio_turn(conn, "T-2", [bytes(3200)])
        conn.until("audio.output.end")
        conn.send("session.end")
        conn.until("session.closed")

    records = [record for record in caplog.records if record.name.startswith("golden_hour.voice")]
    assert records, "the gateway should log lifecycle events"
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "PRIVATE-PATIENT-NOTE" not in logged
    assert "chest pain" not in logged
    assert "SYNTHETIC transcript" not in logged


# ---- dependency -----------------------------------------------------------------------


def test_dependency_returns_mock_in_mock_mode_and_refuses_live_mode(monkeypatch):
    monkeypatch.setenv("SERVICE_MODE", "mock")
    assert isinstance(get_voice_service_for_ws(), MockVoiceService)
    monkeypatch.setenv("SERVICE_MODE", "live")
    with pytest.raises(RuntimeError):
        get_voice_service_for_ws()
