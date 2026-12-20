"""Voice WebSocket gateway for Golden Hour 2.0 at /v2/ws/voice. Owner: M2 (M2-04).

Transport, state and limit rules come from docs/v2/05_VOICE_PROTOCOL.md. The envelope and the
typed events come from contracts/v2/voice.schema.json. Session behaviour is delegated to a
VoiceService (core_v2); the gateway enforces framing, sequence, size, timeout and cleanup rules.

Logging policy: logs carry the session id, event types, sizes, sequence numbers and error codes.
They never carry raw audio, transcripts, observations, GPS or any patient or user text.

Documented gateway decisions (see the protocol doc for the rules they implement):
- The gateway owns the server-to-client `sequence` counter. Events from the service are re-stamped
  in the order they are written to the socket, so gateway-generated errors and drop reports can be
  inserted without a gap.
- The gateway consumes the client sequence number for events it rejects itself (schema failure,
  session_id mismatch, second session.start), so a later correct event is not seen as a gap.
- Binary frames are not counted in `sequence`. Their size and parity are checked here; the sample
  rate is fixed by the audio.start payload in the schema, so it cannot be checked per frame.
- A client event that cannot be parsed as JSON, or whose sequence number is wrong, is fatal:
  the gateway cannot know the sequence state after that.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from collections import deque
from collections.abc import Awaitable, Mapping
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from core_v2.errors import CoreError, ProviderUnavailable, RequestTimeout, VoiceProtocolError
from core_v2.interfaces import VoiceService, VoiceSession
from core_v2.mocks.voice import MockVoiceService
from core_v2.providers.voice import LiveVoiceService, public_message

voice_router = APIRouter()
_LOG = logging.getLogger("golden_hour.voice")

PROTOCOL_VERSION = "2.0"
MAX_BINARY_FRAME_BYTES = 32_000
OUTBOUND_LIMIT = 256
MAX_ERROR_MESSAGE = 300
DEFAULT_IDLE_SECONDS = 60.0
DEFAULT_SESSION_SECONDS = 300.0
DEFAULT_PROVIDER_SECONDS = 10.0
_CLOSE_WAIT_SECONDS = 5.0

CLOSE_NORMAL = 1000
CLOSE_PROTOCOL = 1002
CLOSE_POLICY = 1008
CLOSE_INTERNAL = 1011

INVALID_REQUEST = "INVALID_REQUEST"
PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
INTERNAL_ERROR = "INTERNAL_ERROR"
RATE_LIMITED = "RATE_LIMITED"

_CONTRACT_DIR = Path(__file__).resolve().parents[2] / "contracts" / "v2"
_AUDIO_LIFECYCLE = frozenset({"audio.output.start", "audio.output.end"})
_END = object()  # sentinel: the service event stream has ended


# ---- configuration and schema -------------------------------------------------


def _seconds_from_env(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        _LOG.warning("ignoring invalid %s, using default", name)
        return default
    return value if value > 0 else default


def _load_contract(name: str) -> dict[str, Any]:
    return json.loads((_CONTRACT_DIR / name).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _voice_validator() -> Draft202012Validator:
    voice = _load_contract("voice.schema.json")
    domain = _load_contract("domain.schema.json")
    registry = (
        Registry()
        .with_resource("domain.schema.json", Resource.from_contents(domain, default_specification=DRAFT202012))
        .with_resource("voice.schema.json", Resource.from_contents(voice, default_specification=DRAFT202012))
    )
    return Draft202012Validator(voice, registry=registry)


def is_valid_event(event: Any) -> bool:
    """True when a client JSON event matches the voice.schema.json envelope and typed events."""
    return _voice_validator().is_valid(event)


# ---- dependency ---------------------------------------------------------------

_mock_service: MockVoiceService | None = None
_live_service: LiveVoiceService | None = None


def get_voice_service_for_ws() -> VoiceService:
    """Return the VoiceService for /v2/ws/voice.

    Mock mode: the synthetic MockVoiceService. Real mode: LiveVoiceService (Sarvam STT/TTS and the Anthropic
    extractor). It refuses every session with PROVIDER_UNAVAILABLE while ENABLE_REAL_VOICE is false.
    Tests and the app may override this dependency.
    """
    mode = os.environ.get("SERVICE_MODE", "mock").strip().lower()
    global _mock_service, _live_service
    if mode == "mock":
        if _mock_service is None:
            _mock_service = MockVoiceService()
        return _mock_service
    if mode == "real":
        if _live_service is None:
            _live_service = LiveVoiceService()
        return _live_service
    raise RuntimeError("SERVICE_MODE must be mock or real")


# ---- envelopes ----------------------------------------------------------------


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _error_event(
    *,
    session_id: str | None,
    incident_revision: int | None,
    code: str,
    message: str,
    retryable: bool,
    recoverable: bool,
) -> dict[str, Any]:
    return {
        "protocol_version": PROTOCOL_VERSION,
        "type": "error",
        "session_id": session_id,
        "turn_id": None,
        "incident_revision": incident_revision,
        "sequence": 0,  # re-stamped when written
        "timestamp": _now(),
        "payload": {
            "error": {
                "code": code,
                "message": (message or "voice error")[:MAX_ERROR_MESSAGE],
                "retryable": retryable,
                "request_id": uuid.uuid4().hex,
            },
            "recoverable": recoverable,
        },
    }


def _is_audio_lifecycle(item: Any) -> bool:
    return isinstance(item, Mapping) and item.get("type") in _AUDIO_LIFECYCLE


# ---- outbound queue -----------------------------------------------------------


class _Outbox:
    """Bounded FIFO between the service event stream and the socket writer.

    Backpressure rule: when the queue holds `maxsize` items, the oldest queued audio chunk is
    dropped to make room. Audio chunks carry no sequence number, and the response still ends with
    audio.output.end. JSON events (observations, transcripts, text, errors) are never dropped:
    the producer waits until the writer frees a slot.
    """

    def __init__(self, maxsize: int) -> None:
        self._maxsize = maxsize
        self._items: deque[tuple[Any, str | None]] = deque()
        self._has_items = asyncio.Event()
        self._has_room = asyncio.Event()
        self._has_room.set()
        self.dropped_audio = 0

    def _sync_room(self) -> None:
        if len(self._items) < self._maxsize:
            self._has_room.set()
        else:
            self._has_room.clear()

    def _oldest_audio_index(self) -> int | None:
        for index, (item, _tag) in enumerate(self._items):
            if isinstance(item, (bytes, bytearray)):
                return index
        return None

    def force(self, item: Any, tag: str | None = None) -> None:
        """Append without waiting. Used for gateway errors and the end-of-stream sentinel."""
        self._items.append((item, tag))
        self._has_items.set()
        self._sync_room()

    async def put(self, item: Any, tag: str | None = None) -> bool:
        """Append one item, applying the backpressure rule. Returns True if audio was dropped."""
        dropped = False
        while len(self._items) >= self._maxsize:
            index = self._oldest_audio_index()
            if index is None:
                await self._has_room.wait()
                continue
            del self._items[index]
            self.dropped_audio += 1
            dropped = True
        self.force(item, tag)
        return dropped

    async def get(self) -> tuple[Any, str | None]:
        while not self._items:
            self._has_items.clear()
            await self._has_items.wait()
        entry = self._items.popleft()
        if not self._items:
            self._has_items.clear()
        self._sync_room()
        return entry


# ---- connection ---------------------------------------------------------------


class _Terminate(Exception):
    """Send one error event, then close. Used for protocol faults and provider failures at open."""

    def __init__(self, code: str, message: str, *, close_code: int, retryable: bool = False,
                 recoverable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.close_code = close_code
        self.retryable = retryable
        self.recoverable = recoverable


class _Expired(Exception):
    """Idle or session time limit reached."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _decode(text: str) -> Any:
    try:
        return json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise _Terminate(INVALID_REQUEST, "message is not valid JSON", close_code=CLOSE_PROTOCOL) from exc


class _VoiceConnection:
    def __init__(self, websocket: WebSocket, service: VoiceService) -> None:
        self._ws = websocket
        self._service = service
        self._loop = asyncio.get_running_loop()
        self._idle = _seconds_from_env("VOICE_IDLE_TIMEOUT_SECONDS", DEFAULT_IDLE_SECONDS)
        self._max_session = _seconds_from_env("VOICE_MAX_SESSION_SECONDS", DEFAULT_SESSION_SECONDS)
        self._provider_timeout = _seconds_from_env("VOICE_PROVIDER_TIMEOUT_SECONDS", DEFAULT_PROVIDER_SECONDS)
        self._session: VoiceSession | None = None
        self._outbox = _Outbox(OUTBOUND_LIMIT)
        self._wire_sequence = 0
        self._cancelled: set[str] = set()
        self._audio_response: str | None = None
        self._audio_drop_reported: set[str] = set()
        self._gone = False
        self._reader: asyncio.Task | None = None
        self._writer: asyncio.Task | None = None
        self._last_activity = self._loop.time()

    # ---- top level -------------------------------------------------------

    async def run(self) -> None:
        session_deadline = self._loop.time() + self._max_session
        try:
            await self._handshake(session_deadline)
            await self._serve(session_deadline)
            await self._finish(CLOSE_NORMAL, reason=None)
        except WebSocketDisconnect:
            await self._abort()
        except _Expired as exc:
            await self._finish(CLOSE_NORMAL, reason=exc.reason)
        except _Terminate as exc:
            await self._fail(exc)
        except Exception as exc:  # noqa: BLE001 - never leak a traceback to the socket
            _LOG.error("voice gateway internal error type=%s", type(exc).__name__)
            await self._fail(_Terminate(INTERNAL_ERROR, "internal error", close_code=CLOSE_INTERNAL))
        finally:
            self._forget_rate_limit()

    async def _handshake(self, session_deadline: float) -> None:
        message = await self._receive(session_deadline)
        text = message.get("text")
        if text is None:
            raise _Terminate(INVALID_REQUEST, "first message must be a session.start text frame",
                             close_code=CLOSE_PROTOCOL)
        event = _decode(text)
        if not isinstance(event, Mapping) or event.get("protocol_version") != PROTOCOL_VERSION:
            raise _Terminate(INVALID_REQUEST, "unsupported protocol version", close_code=CLOSE_POLICY)
        if event.get("type") != "session.start" or event.get("sequence") != 0 or not is_valid_event(event):
            raise _Terminate(INVALID_REQUEST, "first message must be a valid session.start with sequence 0",
                             close_code=CLOSE_PROTOCOL)
        _LOG.info("voice session.start received")
        try:
            session = await asyncio.wait_for(self._service.open_session(event["payload"]), self._provider_timeout)
        except TimeoutError as exc:
            raise _Terminate(PROVIDER_UNAVAILABLE, "voice provider did not start", close_code=CLOSE_INTERNAL,
                             retryable=True, recoverable=True) from exc
        except VoiceProtocolError as exc:
            raise _Terminate(INVALID_REQUEST, str(exc), close_code=CLOSE_PROTOCOL) from exc
        except Exception as exc:
            _LOG.warning("voice provider failed to open type=%s", type(exc).__name__)
            raise _Terminate(PROVIDER_UNAVAILABLE, public_message(exc), close_code=CLOSE_INTERNAL,
                             retryable=True, recoverable=True) from exc
        session.expected_client_sequence += 1  # session.start consumed client sequence 0
        self._session = session
        _LOG.info("voice session opened session_id=%s", session.session_id)
        self._reader = asyncio.create_task(self._read_events(), name="voice-read")
        self._writer = asyncio.create_task(self._write_events(), name="voice-write")

    async def _serve(self, session_deadline: float) -> None:
        while True:
            message = await self._receive(session_deadline)
            self._charge_rate_limit()
            data = message.get("bytes")
            if data is not None:
                await self._on_audio(bytes(data))
                continue
            text = message.get("text")
            if text is not None and await self._on_event(text):
                return

    # ---- rate limit ------------------------------------------------------

    def _ws_limiter(self) -> Any | None:
        """The per-session limiter installed by api.v2.security.install_security, or None when absent."""
        return getattr(self._ws.app.state, "v2_ws_limiter", None)

    def _charge_rate_limit(self) -> None:
        """One token per client message. Over the limit: RATE_LIMITED (retryable), then the session closes."""
        limiter = self._ws_limiter()
        if limiter is None or self._session is None:
            return
        if limiter.try_take(self._session.session_id) > 0:
            _LOG.info("voice rate limit reached session_id=%s", self._session.session_id)
            raise _Terminate(RATE_LIMITED, "too many messages; retry later", close_code=CLOSE_POLICY,
                             retryable=True, recoverable=False)

    def _forget_rate_limit(self) -> None:
        limiter = self._ws_limiter()
        if limiter is not None and self._session is not None:
            limiter.forget(self._session.session_id)

    # ---- inbound ---------------------------------------------------------

    async def _receive(self, session_deadline: float) -> Mapping[str, Any]:
        idle_deadline = self._last_activity + self._idle
        deadline = min(idle_deadline, session_deadline)
        remaining = deadline - self._loop.time()
        reason = "idle_timeout" if idle_deadline <= session_deadline else "session_timeout"
        if remaining <= 0:
            raise _Expired(reason)
        try:
            message = await asyncio.wait_for(self._ws.receive(), remaining)
        except TimeoutError as exc:
            raise _Expired(reason) from exc
        if message.get("type") == "websocket.disconnect":
            raise WebSocketDisconnect(message.get("code", CLOSE_NORMAL))
        self._last_activity = self._loop.time()
        return message

    async def _on_audio(self, data: bytes) -> None:
        session = self._session
        assert session is not None
        if len(data) > MAX_BINARY_FRAME_BYTES:
            self._report(INVALID_REQUEST, f"binary frame exceeds {MAX_BINARY_FRAME_BYTES} bytes",
                         recoverable=True)
            return
        if len(data) % 2:
            self._report(INVALID_REQUEST, "pcm_s16le frames must have an even byte count", recoverable=True)
            return
        await self._guarded(self._service.handle_audio(session, data))

    async def _on_event(self, text: str) -> bool:
        """Handle one client JSON event. Returns True when the client ended the session."""
        session = self._session
        assert session is not None
        event = _decode(text)
        if not isinstance(event, Mapping):
            raise _Terminate(INVALID_REQUEST, "event must be a JSON object", close_code=CLOSE_PROTOCOL)
        if event.get("protocol_version") != PROTOCOL_VERSION:
            raise _Terminate(INVALID_REQUEST, "unsupported protocol version", close_code=CLOSE_POLICY)
        sequence = event.get("sequence")
        if type(sequence) is not int or sequence != session.expected_client_sequence:
            raise _Terminate(INVALID_REQUEST,
                             f"sequence gap: expected {session.expected_client_sequence}",
                             close_code=CLOSE_PROTOCOL)
        kind = event.get("type")
        problem = None
        if kind == "session.start":
            problem = "session already started"
        elif event.get("session_id") != session.session_id:
            problem = "session_id does not match this session"
        elif not is_valid_event(event):
            problem = "event failed schema validation"
        if problem is not None:
            session.expected_client_sequence += 1  # the client used this sequence number
            self._report(INVALID_REQUEST, problem, recoverable=True)
            return False

        if kind == "response.cancel":
            # Register before dispatch so queued output for this response is dropped by the writer.
            self._cancelled.add(event["payload"]["response_id"])
        await self._guarded(self._service.handle_event(session, event))
        return kind == "session.end"  # the service has closed; _finish sends the close frame

    async def _guarded(self, call: Awaitable[Any]) -> bool:
        """Run one service call under the provider timeout. Reports recoverable errors; returns success."""
        try:
            await asyncio.wait_for(call, self._provider_timeout)
            return True
        except VoiceProtocolError as exc:
            self._report(INVALID_REQUEST, str(exc), recoverable=True)
        except TimeoutError:
            _LOG.warning("voice provider timed out session_id=%s", self._session_id())
            self._report(PROVIDER_UNAVAILABLE, "voice provider timed out", recoverable=True, retryable=True)
        except (ProviderUnavailable, RequestTimeout, CoreError) as exc:
            _LOG.warning("voice provider failed session_id=%s type=%s", self._session_id(), type(exc).__name__)
            self._report(PROVIDER_UNAVAILABLE, public_message(exc), recoverable=True, retryable=True)
        except Exception as exc:  # noqa: BLE001 - any other failure from a provider is PROVIDER_UNAVAILABLE
            _LOG.warning("voice provider failed session_id=%s type=%s", self._session_id(), type(exc).__name__)
            self._report(PROVIDER_UNAVAILABLE, "voice provider unavailable", recoverable=True, retryable=True)
        return False

    # ---- outbound --------------------------------------------------------

    def _session_id(self) -> str | None:
        return self._session.session_id if self._session is not None else None

    def _report(self, code: str, message: str, *, recoverable: bool, retryable: bool = False) -> None:
        """Queue an error event for the client. Only valid once a session exists."""
        session = self._session
        assert session is not None
        self._outbox.force(_error_event(
            session_id=session.session_id,
            incident_revision=session.incident_revision,
            code=code,
            message=message,
            retryable=retryable,
            recoverable=recoverable,
        ))
        _LOG.info("voice error sent session_id=%s code=%s", session.session_id, code)

    def _tag(self, item: Any) -> str | None:
        """Return the response id an outbound item belongs to, for cancellation filtering."""
        if isinstance(item, (bytes, bytearray)):
            return self._audio_response
        if not isinstance(item, Mapping):
            return None
        kind = item.get("type")
        payload = item.get("payload")
        response_id = payload.get("response_id") if isinstance(payload, Mapping) else None
        if kind == "audio.output.start":
            self._audio_response = response_id
        elif kind == "audio.output.end" and self._audio_response == response_id:
            self._audio_response = None
        return response_id if isinstance(response_id, str) else None

    async def _read_events(self) -> None:
        session = self._session
        assert session is not None
        try:
            async for item in self._service.events(session):
                tag = self._tag(item)
                if await self._outbox.put(item, tag):
                    response = self._audio_response or ""
                    if response not in self._audio_drop_reported:
                        self._audio_drop_reported.add(response)
                        self._report(INTERNAL_ERROR, "outbound audio queue full; oldest audio dropped",
                                     recoverable=True, retryable=True)
        except Exception as exc:  # noqa: BLE001 - a provider stream failure ends the stream, not the process
            _LOG.warning("voice event stream failed session_id=%s type=%s", session.session_id,
                         type(exc).__name__)
        finally:
            self._outbox.force(_END)

    async def _write_events(self) -> None:
        while True:
            item, tag = await self._outbox.get()
            if item is _END:
                return
            if tag is not None and tag in self._cancelled and not _is_audio_lifecycle(item):
                continue  # late output for a cancelled response
            await self._send(item)

    async def _send(self, item: Any) -> None:
        if self._gone:
            return
        try:
            if isinstance(item, (bytes, bytearray)):
                await self._ws.send_bytes(bytes(item))
                return
            envelope = dict(item)
            envelope["sequence"] = self._wire_sequence
            self._wire_sequence += 1
            await self._ws.send_text(json.dumps(envelope, separators=(",", ":")))
            _LOG.debug("voice event sent type=%s sequence=%s", envelope.get("type"), envelope["sequence"])
        except Exception as exc:  # noqa: BLE001 - any send failure means the client is gone
            self._gone = True
            _LOG.info("voice client gone type=%s", type(exc).__name__)

    # ---- teardown --------------------------------------------------------

    async def _close_service(self, reason: str) -> None:
        if self._session is None:
            return
        try:
            await asyncio.wait_for(self._service.close_session(self._session, reason), _CLOSE_WAIT_SECONDS)
        except Exception as exc:  # noqa: BLE001 - a failed provider close must not block socket close
            _LOG.warning("voice close failed session_id=%s type=%s", self._session.session_id,
                         type(exc).__name__)

    async def _flush(self) -> None:
        tasks = [task for task in (self._reader, self._writer) if task is not None]
        if not tasks:
            return
        _done, pending = await asyncio.wait(tasks, timeout=_CLOSE_WAIT_SECONDS)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    async def _close_socket(self, code: int) -> None:
        if self._gone:
            return
        try:
            await self._ws.close(code=code)
        except Exception as exc:  # noqa: BLE001 - the socket may already be gone
            _LOG.debug("voice close frame not sent type=%s", type(exc).__name__)

    async def _finish(self, code: int, *, reason: str | None) -> None:
        """Normal end: send session.closed through the queue, flush, then close the socket."""
        if self._session is not None:
            await self._close_service(reason or "client_ended")
            await self._flush()
        if self._session is not None:
            _LOG.info("voice session closed session_id=%s reason=%s", self._session.session_id,
                      reason or "client_ended")
        await self._close_socket(code)

    async def _fail(self, exc: _Terminate) -> None:
        """Protocol fault or provider failure: error event, session.closed if a session exists, close."""
        if self._session is None:
            await self._send(_error_event(session_id=None, incident_revision=None, code=exc.code,
                                          message=exc.message, retryable=exc.retryable,
                                          recoverable=exc.recoverable))
            await self._close_socket(exc.close_code)
            return
        self._outbox.force(_error_event(
            session_id=self._session.session_id,
            incident_revision=self._session.incident_revision,
            code=exc.code,
            message=exc.message,
            retryable=exc.retryable,
            recoverable=exc.recoverable,
        ))
        await self._finish(exc.close_code, reason="error")

    async def _abort(self) -> None:
        """Client disconnected: stop all tasks, release the service session, never send again."""
        self._gone = True
        tasks = [task for task in (self._reader, self._writer) if task is not None]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if self._session is None:
            return
        for task in list(self._session.tasks):
            task.cancel()
        queue = self._session.outbound
        while not queue.empty():  # the reader is gone; make room so close_session cannot block
            queue.get_nowait()
        await self._close_service("client_ended")
        _LOG.info("voice session aborted on disconnect session_id=%s", self._session.session_id)


@voice_router.websocket("/v2/ws/voice")
async def voice_websocket(
    websocket: WebSocket,
    service: Annotated[VoiceService, Depends(get_voice_service_for_ws)],
) -> None:
    await websocket.accept()
    await _VoiceConnection(websocket, service).run()
