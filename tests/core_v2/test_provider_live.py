"""Unit tests for the live provider adapters and LiveVoiceService. Owner: M1.

No network: HTTP goes through httpx.MockTransport and the voice service gets fake provider objects.
The fake key must never appear in any output. Run:
  PYTHONPATH=. pytest tests/core_v2/test_provider_live.py -q -p no:cacheprovider
"""
from __future__ import annotations

import asyncio
import base64
import json
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from api.v2.config import V2Settings
from api.v2.security import StartupConfigError, validate_startup
from core_v2.errors import InvalidRequest, ProviderUnavailable, RequestTimeout, VoiceProtocolError
from core_v2.providers import (
    AnthropicLLMExtractor,
    ExtractionRequest,
    ExtractionResult,
    InvalidModelOutput,
    LiveVoiceService,
    SarvamSTT,
    SarvamTTS,
    TranscriptEvent,
)
from core_v2.providers.base import TTS_CHUNK_BYTES
from core_v2.providers.llm import (
    apply_vocabulary,
    extraction_schema,
    load_vocabulary,
    to_domain_observation,
    validate_extraction_output,
)
from core_v2.providers.stt import MAX_BUFFER_BYTES
from core_v2.providers.tts import TTS_SAMPLE_RATE_HZ
from core_v2.providers.voice import public_message

FAKE_KEY = "sk-test-FAKE-KEY-0000000000"
SARVAM_FAKE = "sarvam-test-FAKE-0000000000"
INCIDENT = str(uuid.UUID("11111111-2222-4333-8444-555555555555"))


@pytest.fixture()
def live_env(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-haiku-5-5")
    monkeypatch.setenv("SARVAM_API_KEY", SARVAM_FAKE)
    monkeypatch.setenv("SARVAM_STT_MODEL", "saaras:v4")
    monkeypatch.setenv("SARVAM_TTS_MODEL", "bulbul:v4-flash")
    monkeypatch.setenv("ENABLE_REAL_LLM", "true")
    monkeypatch.setenv("ENABLE_REAL_VOICE", "true")
    return monkeypatch


def _run(coro):
    return asyncio.run(coro)


def _request(transcript: str = "difficulty breathing") -> ExtractionRequest:
    return ExtractionRequest(transcript=transcript, language="en", patient_id="P1", turn_id="T-1",
                             incident_revision=1)


def _tool_reply(tool_input: Any, stop_reason: str = "tool_use") -> httpx.Response:
    body = {"content": [{"type": "tool_use", "id": "tu_1", "name": "record_observations", "input": tool_input}],
            "stop_reason": stop_reason}
    return httpx.Response(200, json=body)


async def _chunks(data: list[bytes]) -> AsyncIterator[bytes]:
    for chunk in data:
        yield chunk


async def _stalled() -> AsyncIterator[bytes]:
    await asyncio.sleep(1.0)
    yield bytes(320)


# ---- flags, keys and startup -------------------------------------------------------------------

@pytest.mark.parametrize("flag_value", [None, "false", "0"])
def test_flag_false_or_absent_refuses_every_real_adapter(monkeypatch, live_env, flag_value):
    monkeypatch.setenv("ENABLE_REAL_LLM", flag_value) if flag_value else monkeypatch.delenv("ENABLE_REAL_LLM")
    monkeypatch.setenv("ENABLE_REAL_VOICE", flag_value) if flag_value else monkeypatch.delenv("ENABLE_REAL_VOICE")

    with pytest.raises(ProviderUnavailable) as llm:
        _run(AnthropicLLMExtractor().extract(_request()))
    assert llm.value.details["reason"] == "provider_disabled"

    async def stt():
        return [e async for e in SarvamSTT().stream(_chunks([bytes(320)]), language="en")]

    async def tts():
        return [c async for c in SarvamTTS().synthesize("Hello.", language="en")]

    for run in (stt, tts):
        with pytest.raises(ProviderUnavailable) as voice:
            _run(run())
        assert voice.value.details["reason"] == "provider_disabled"


def test_flag_true_with_missing_key_names_the_variable_not_a_value(monkeypatch):
    monkeypatch.setenv("ENABLE_REAL_LLM", "true")
    monkeypatch.setenv("ENABLE_REAL_VOICE", "true")
    monkeypatch.setenv("SARVAM_API_KEY", SARVAM_FAKE)
    env = {"ENABLE_REAL_LLM": "true", "ENABLE_REAL_VOICE": "true", "SARVAM_API_KEY": SARVAM_FAKE,
           "ANTHROPIC_API_KEY": "", "OSRM_URL": "http://127.0.0.1:5000"}
    settings = V2Settings(service_mode="real", database_url="sqlite:///x.db", osrm_url="http://127.0.0.1:5000")
    with pytest.raises(StartupConfigError) as info:
        validate_startup(settings, env)
    assert "ANTHROPIC_API_KEY is required" in str(info.value)
    assert SARVAM_FAKE not in str(info.value)
    assert FAKE_KEY not in str(info.value)


def test_flag_true_with_placeholder_key_is_refused_without_echoing_it():
    env = {"ENABLE_REAL_VOICE": "true", "SARVAM_API_KEY": "your-key-here"}
    settings = V2Settings(service_mode="mock")
    with pytest.raises(StartupConfigError) as info:
        validate_startup(settings, env)
    assert "SARVAM_API_KEY" in str(info.value)
    assert "your-key-here" not in str(info.value)


def test_mock_mode_needs_no_provider_key():
    assert validate_startup(V2Settings(service_mode="mock"), {"ENABLE_REAL_LLM": "false"}) is not None


def test_public_message_never_carries_details_beyond_safe_reasons():
    assert "ENABLE_REAL_VOICE" in public_message(ProviderUnavailable(
        "Voice is disabled. Set ENABLE_REAL_VOICE=true", details={"reason": "provider_disabled"}))
    assert public_message(ProviderUnavailable("boom " + FAKE_KEY, details={"reason": "network"})) == \
        "voice provider unavailable"
    assert public_message(InvalidModelOutput("code_pattern")) == \
        "model output was rejected; continue with the manual path"


def test_service_repr_never_contains_a_key(live_env):
    assert FAKE_KEY not in repr(LiveVoiceService()) and SARVAM_FAKE not in repr(LiveVoiceService())
    assert FAKE_KEY not in repr(AnthropicLLMExtractor())


# ---- Anthropic adapter -------------------------------------------------------------------------

def test_llm_sends_key_in_header_and_forces_vocabulary_tool(live_env):
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["key"] = request.headers.get("x-api-key")
        seen["body"] = json.loads(request.content)
        return _tool_reply({"observations": [{"code": "chest_pain", "value": True}]})

    result = _run(AnthropicLLMExtractor(transport=httpx.MockTransport(handler)).extract(_request()))
    assert seen["key"] == FAKE_KEY
    body = seen["body"]
    assert body["tool_choice"] == {"type": "tool", "name": "record_observations"}
    assert body["tools"][0]["input_schema"]["properties"]["observations"]["items"]["properties"]["code"]["enum"] == \
        sorted(load_vocabulary())
    assert body["tools"][0]["input_schema"]["additionalProperties"] is False
    assert result.observations[0]["code"] == "chest_pain"
    assert result.observations[0]["status"] == "reported"


def test_llm_drops_codes_and_values_outside_the_vocabulary(live_env):
    reply = {"observations": [
        {"code": "consciousness", "value": "alert"},  # in vocabulary, allowed enum value
        {"code": "consciousness", "value": "invented_state"},  # enum value not allowed
        {"code": "chest_pain", "value": "yes"},  # boolean expected
        {"code": "heart_attack", "value": True},  # not in vocabulary
    ]}
    result = _run(AnthropicLLMExtractor(transport=httpx.MockTransport(lambda r: _tool_reply(reply)))
                  .extract(_request()))
    assert [(o["code"], o["value"]) for o in result.observations] == [("consciousness", "alert")]
    assert result.dropped == 3


def test_llm_null_value_stays_unknown_not_absent(live_env):
    reply = {"observations": [{"code": "bleeding", "value": None}]}
    result = _run(AnthropicLLMExtractor(transport=httpx.MockTransport(lambda r: _tool_reply(reply)))
                  .extract(_request()))
    assert result.observations[0]["status"] == "unknown"
    assert result.observations[0]["value"] is None


@pytest.mark.parametrize("handler", [
    lambda r: httpx.Response(500, text="server error"),
    lambda r: httpx.Response(429, text="slow down"),
])
def test_llm_http_error_is_retryable_provider_unavailable(live_env, handler):
    with pytest.raises(ProviderUnavailable) as info:
        _run(AnthropicLLMExtractor(transport=httpx.MockTransport(handler)).extract(_request()))
    assert info.value.retryable is True
    assert info.value.details["reason"] == "http_status"
    assert info.value.details["status"] in (500, 429)
    assert FAKE_KEY not in info.value.message


@pytest.mark.parametrize("handler", [
    lambda r: httpx.Response(200, text="not json at all"),
    lambda r: httpx.Response(200, json={"content": [{"type": "text", "text": "hi"}], "stop_reason": "end_turn"}),
    lambda r: httpx.Response(200, json={"content": [], "stop_reason": "max_tokens"}),
    lambda r: _tool_reply({"observations": [], "destination": "H1"}),
])
def test_llm_malformed_or_unsafe_reply_is_an_explicit_recoverable_error(live_env, handler):
    with pytest.raises(InvalidModelOutput) as info:
        _run(AnthropicLLMExtractor(transport=httpx.MockTransport(handler)).extract(_request()))
    assert info.value.code == "PROVIDER_UNAVAILABLE"
    assert info.value.retryable is True


def test_llm_timeout_and_network_errors_are_typed(live_env):
    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    def network(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(RequestTimeout) as slow:
        _run(AnthropicLLMExtractor(transport=httpx.MockTransport(timeout)).extract(_request()))
    assert slow.value.retryable is True
    with pytest.raises(ProviderUnavailable) as down:
        _run(AnthropicLLMExtractor(transport=httpx.MockTransport(network)).extract(_request()))
    assert down.value.details["reason"] == "network"


def test_vocabulary_is_loaded_and_matches_the_schema_enum():
    vocab = load_vocabulary()
    assert {"breathing_difficulty", "chest_pain", "consciousness"} <= set(vocab)
    assert extraction_schema(vocab)["properties"]["observations"]["items"]["properties"]["code"]["enum"] == \
        sorted(vocab)


def test_domain_observation_shape_has_no_patient_id_and_has_observed_at():
    obs = validate_extraction_output({"observations": [{"code": "chest_pain", "value": True}]},
                                     patient_id="P1", turn_id="T-9")[0]
    kept, dropped = apply_vocabulary((obs,))
    domain = to_domain_observation(kept[0], "2026-12-20T10:00:00Z")
    assert set(domain) == {"observation_id", "code", "value", "status", "source", "observed_at"}
    assert dropped == 0 and domain["status"] == "reported" and domain["source"] == "voice"


# ---- Sarvam STT adapter -------------------------------------------------------------------------

def test_stt_posts_multipart_with_key_header_and_returns_final_transcript(live_env):
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["key"] = request.headers.get("api-subscription-key")
        seen["content"] = request.content
        return httpx.Response(200, json={"transcript": "breathing difficulty"})

    async def run():
        return [e async for e in SarvamSTT(transport=httpx.MockTransport(handler))
                .stream(_chunks([bytes(3200)]), language="en")]

    events = _run(run())
    assert events == [TranscriptEvent(kind="final", text="breathing difficulty", language=None)]
    assert seen["key"] == SARVAM_FAKE
    assert b'name="model"' in seen["content"] and b"saaras:v4" in seen["content"]
    assert b"pcm_s16le" in seen["content"]


@pytest.mark.parametrize("handler, expected", [
    (lambda r: httpx.Response(200, json=["not", "an", "object"]), ProviderUnavailable),
    (lambda r: httpx.Response(200, text="<html>"), ProviderUnavailable),
    (lambda r: httpx.Response(200, json={"transcript": 42}), ProviderUnavailable),
    (lambda r: httpx.Response(503, text="busy"), ProviderUnavailable),
    (lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("slow")), RequestTimeout),
])
def test_stt_malformed_timeout_and_error_replies(live_env, handler, expected):
    async def run():
        return [e async for e in SarvamSTT(transport=httpx.MockTransport(handler))
                .stream(_chunks([bytes(3200)]), language="en")]

    with pytest.raises(expected):
        _run(run())


def test_stt_stalled_audio_times_out_and_oversize_turn_is_refused(live_env):
    async def stalled():
        return [e async for e in SarvamSTT(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
                .stream(_stalled(), language="en", idle_timeout_s=0.05)]

    with pytest.raises(RequestTimeout):
        _run(stalled())

    big = [bytes(32_000)] * (MAX_BUFFER_BYTES // 32_000 + 2)

    async def oversize():
        return [e async for e in SarvamSTT(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
                .stream(_chunks(big), language="en")]

    with pytest.raises(InvalidRequest):
        _run(oversize())


# ---- Sarvam TTS adapter -------------------------------------------------------------------------

def _wav(pcm: bytes) -> bytes:
    header = b"RIFF" + (36 + len(pcm)).to_bytes(4, "little") + b"WAVE" + b"fmt " + (16).to_bytes(4, "little")
    header += (1).to_bytes(2, "little") + (1).to_bytes(2, "little") + (16000).to_bytes(4, "little")
    header += (32000).to_bytes(4, "little") + (2).to_bytes(2, "little") + (16).to_bytes(2, "little")
    return header + b"data" + len(pcm).to_bytes(4, "little") + pcm


class _Chunks(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks

    async def __aiter__(self):
        for chunk in self._chunks:
            yield chunk


def test_tts_stream_strips_wav_header_split_across_chunks(live_env):
    pcm = bytes(range(64))
    wav = _wav(pcm)
    chunks = [wav[:5], wav[5:34], wav[34:]]
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(200, stream=_Chunks(chunks))

    async def run():
        return [c async for c in SarvamTTS(transport=httpx.MockTransport(handler)).stream("Hi.", language="en")]

    out = _run(run())
    assert b"".join(out) == pcm
    assert seen["url"].endswith("/text-to-speech/stream")


def test_tts_stream_keeps_raw_pcm_without_a_header(live_env):
    pcm = bytes(range(40))
    chunks = [pcm[:10], pcm[10:]]

    async def run():
        transport = httpx.MockTransport(lambda r: httpx.Response(200, stream=_Chunks(chunks)))
        return [c async for c in SarvamTTS(transport=transport).stream("Hi.", language="en")]

    assert b"".join(_run(run())) == pcm


def test_tts_strips_wav_header_and_chunks_to_protocol_size(live_env):
    pcm = bytes(TTS_CHUNK_BYTES * 2 + 640)
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["key"] = request.headers.get("api-subscription-key")
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"audios": [base64.b64encode(_wav(pcm)).decode()]})

    async def run():
        return [c async for c in SarvamTTS(transport=httpx.MockTransport(handler))
                .synthesize("Please review.", language="ta")]

    chunks = _run(run())
    assert b"".join(chunks) == pcm
    assert [len(c) for c in chunks] == [TTS_CHUNK_BYTES, TTS_CHUNK_BYTES, 640]
    assert seen["key"] == SARVAM_FAKE
    assert seen["body"]["language_code"] == "ta-IN"
    assert seen["body"]["model"] == "bulbul:v4-flash"
    assert seen["body"]["speech_sample_rate"] == TTS_SAMPLE_RATE_HZ


@pytest.mark.parametrize("handler, expected", [
    (lambda r: httpx.Response(200, json={}), ProviderUnavailable),
    (lambda r: httpx.Response(200, json={"audios": ["!!!not base64"]}), ProviderUnavailable),
    (lambda r: httpx.Response(200, json=["list"]), ProviderUnavailable),
    (lambda r: httpx.Response(200, text="not json"), ProviderUnavailable),
    (lambda r: httpx.Response(401, text="no"), ProviderUnavailable),
    (lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("slow")), RequestTimeout),
])
def test_tts_malformed_auth_and_timeout(live_env, handler, expected):
    async def run():
        return [c async for c in SarvamTTS(transport=httpx.MockTransport(handler)).synthesize("Hi.", language="en")]

    with pytest.raises(expected):
        _run(run())


def test_tts_rejects_bad_language_and_text_before_any_call(live_env):
    async def run(text, language):
        return [c async for c in SarvamTTS(transport=httpx.MockTransport(lambda r: pytest.fail("no call")))
                .synthesize(text, language=language)]

    with pytest.raises(InvalidRequest):
        _run(run("hi", "fr"))
    with pytest.raises(InvalidRequest):
        _run(run("", "en"))


# ---- LiveVoiceService with fake providers ------------------------------------------------------

class FakeLLM:
    def __init__(self, observations: tuple = (), error: Exception | None = None) -> None:
        self.observations = observations
        self.error = error
        self.calls = 0

    async def extract(self, request: ExtractionRequest) -> ExtractionResult:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return ExtractionResult(observations=self.observations)


class FakeSTT:
    def __init__(self, text: str = "breathing difficulty", error: Exception | None = None) -> None:
        self.text = text
        self.error = error

    async def stream(self, audio, *, language, idle_timeout_s=10.0):
        async for _ in audio:
            pass
        if self.error is not None:
            raise self.error
        yield TranscriptEvent(kind="final", text=self.text)


class FakeTTS:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls = 0

    async def synthesize(self, text, *, language):
        self.calls += 1
        if self.error is not None:
            raise self.error
        yield bytes(TTS_CHUNK_BYTES)
        yield bytes(TTS_CHUNK_BYTES)


def _proposal() -> tuple:
    return validate_extraction_output({"observations": [{"code": "breathing_difficulty", "value": True}]},
                                      patient_id="P1", turn_id="T")


def _service(llm=None, stt=None, tts=None) -> LiveVoiceService:
    return LiveVoiceService(llm=llm or FakeLLM(_proposal()), stt=stt or FakeSTT(), tts=tts or FakeTTS())


async def _open(service, patients=("P1",)):
    session = await service.open_session({"language": "en", "incident_id": INCIDENT})
    session.expected_client_sequence += 1  # the gateway consumes client sequence 0 for session.start
    await _send(service, session, "context.update", {"incident": {"patients": [{"patient_id": p} for p in patients]}},
                revision=1)
    return session


async def _send(service, session, kind, payload=None, *, turn_id=None, revision=None):
    event = {"protocol_version": "2.0", "type": kind, "session_id": session.session_id, "turn_id": turn_id,
             "incident_revision": revision, "sequence": session.expected_client_sequence,
             "timestamp": "2026-12-20T10:00:00Z", "payload": payload or {}}
    await service.handle_event(session, event)  # the service advances expected_client_sequence itself


async def _finish(service, session) -> list:
    while session.tasks:
        await asyncio.sleep(0.01)
    await service.close_session(session, "client_ended")
    out: list = []
    async for item in service.events(session):
        out.append(item)
    return out


def _kinds(items: list) -> list[str]:
    return [item["type"] if isinstance(item, dict) else "audio" for item in items]


def test_voice_refuses_session_when_flag_is_off(monkeypatch, live_env):
    monkeypatch.setenv("ENABLE_REAL_VOICE", "false")
    with pytest.raises(ProviderUnavailable) as info:
        _run(_service().open_session({"language": "en", "incident_id": INCIDENT}))
    assert info.value.details["reason"] == "provider_disabled"


def test_voice_text_turn_proposes_observation_then_speaks_review_prompt(live_env):
    async def run():
        service = _service()
        session = await _open(service)
        await _send(service, session, "text.input", {"text": "difficulty breathing"}, turn_id="T-1", revision=1)
        return await _finish(service, session), service

    items, service = _run(run())
    kinds = _kinds(items)
    assert kinds[0] == "session.ready"
    assert kinds.index("transcript.final") < kinds.index("observation.proposed") < kinds.index("audio.output.start")
    assert kinds[-1] == "session.closed"
    proposed = next(i for i in items if isinstance(i, dict) and i["type"] == "observation.proposed")
    obs = proposed["payload"]["observations"][0]
    assert proposed["payload"]["patient_id"] == "P1"
    assert obs["status"] == "reported" and obs["source"] == "voice" and "observed_at" in obs
    assert "patient_id" not in obs
    assert kinds.count("audio") == 2
    start = next(i for i in items if isinstance(i, dict) and i["type"] == "audio.output.start")
    assert start["payload"]["sample_rate_hz"] == TTS_SAMPLE_RATE_HZ
    assert service._conversations == {}  # state removed at close


def test_voice_confirm_changes_status_only_for_matching_proposals(live_env):
    async def run():
        service = _service()
        session = await _open(service)
        seen: list = []

        async def consume():
            async for item in service.events(session):
                seen.append(item)

        consumer = asyncio.create_task(consume())
        await _send(service, session, "text.input", {"text": "difficulty breathing"}, turn_id="T-1", revision=1)
        while not any(isinstance(i, dict) and i["type"] == "observation.proposed" for i in seen):
            await asyncio.sleep(0.01)
        proposed = next(i for i in seen if isinstance(i, dict) and i["type"] == "observation.proposed")
        obs = proposed["payload"]["observations"][0]
        await _send(service, session, "observation.confirm", {
            "patient_id": "P1",
            "observations": [
                {**obs, "value": False},  # value does not match: ignored
                {**obs, "observation_id": "OBS-invented-0"},  # unknown id: ignored
                obs,
            ],
        }, turn_id="T-1", revision=1)
        while session.tasks:
            await asyncio.sleep(0.01)
        await service.close_session(session, "client_ended")
        await consumer
        return seen

    items = _run(run())
    updated = [i for i in items if isinstance(i, dict) and i["type"] == "observation.updated"]
    assert len(updated) == 1
    assert [o["status"] for o in updated[0]["payload"]["observations"]] == ["confirmed"]


def test_voice_requires_a_single_patient_and_never_calls_the_extractor(live_env):
    llm = FakeLLM(_proposal())

    async def run():
        service = _service(llm=llm)
        session = await _open(service, patients=("P1", "P2"))
        await _send(service, session, "text.input", {"text": "difficulty breathing"}, turn_id="T-1", revision=1)
        return await _finish(service, session)

    items = _run(run())
    assert llm.calls == 0
    error = next(i for i in items if isinstance(i, dict) and i["type"] == "error")
    assert error["payload"]["error"]["code"] == "INVALID_REQUEST"
    assert error["payload"]["error"]["retryable"] is False


def test_voice_llm_outage_keeps_transcript_and_reports_recoverable_error(live_env):
    async def run():
        service = _service(llm=FakeLLM(error=ProviderUnavailable("LLM provider returned HTTP 500",
                                                                  details={"reason": "http_status", "status": 500})))
        session = await _open(service)
        await _send(service, session, "text.input", {"text": "manual text still works"}, turn_id="T-1", revision=1)
        return await _finish(service, session)

    items = _run(run())
    kinds = _kinds(items)
    assert "transcript.final" in kinds and "observation.proposed" not in kinds
    error = next(i for i in items if isinstance(i, dict) and i["type"] == "error")
    assert error["payload"]["error"]["code"] == "PROVIDER_UNAVAILABLE"
    assert error["payload"]["error"]["retryable"] is True
    assert error["payload"]["recoverable"] is True
    assert "500" not in error["payload"]["error"]["message"]  # the socket never sees the HTTP status


def test_voice_stt_timeout_is_retryable_and_session_stays_open(live_env):
    async def run():
        service = _service(stt=FakeSTT(error=RequestTimeout("Sarvam STT timed out")))
        session = await _open(service)
        await _send(service, session, "audio.start", {"format": "pcm_s16le", "sample_rate_hz": 16000, "channels": 1},
                    turn_id="T-1", revision=1)
        await service.handle_audio(session, bytes(3200))
        await _send(service, session, "audio.commit", {}, turn_id="T-1", revision=1)
        return await _finish(service, session)

    items = _run(run())
    error = next(i for i in items if isinstance(i, dict) and i["type"] == "error")
    assert error["payload"]["error"]["code"] == "PROVIDER_UNAVAILABLE"
    assert error["payload"]["error"]["retryable"] is True
    assert "timed out" in error["payload"]["error"]["message"]


def test_voice_tts_outage_keeps_text_and_sends_no_audio(live_env):
    async def run():
        service = _service(tts=FakeTTS(error=ProviderUnavailable("Sarvam TTS returned HTTP 503",
                                                                  details={"reason": "http_status", "status": 503})))
        session = await _open(service)
        await _send(service, session, "text.input", {"text": "difficulty breathing"}, turn_id="T-1", revision=1)
        return await _finish(service, session)

    items = _run(run())
    kinds = _kinds(items)
    assert "observation.proposed" in kinds and "assistant.text.final" in kinds
    assert "audio.output.start" not in kinds and "audio" not in kinds
    assert any(i["type"] == "error" and i["payload"]["error"]["code"] == "PROVIDER_UNAVAILABLE"
               for i in items if isinstance(i, dict))


def test_voice_audio_buffer_is_bounded_and_turn_must_be_open(live_env):
    async def run():
        service = _service()
        session = await _open(service)
        with pytest.raises(VoiceProtocolError):
            await service.handle_audio(session, bytes(320))  # no open turn
        await _send(service, session, "audio.start", {"format": "pcm_s16le", "sample_rate_hz": 16000, "channels": 1},
                    turn_id="T-1", revision=1)
        big = bytes(32_000)
        for _ in range(MAX_BUFFER_BYTES // 32_000):
            await service.handle_audio(session, big)
        with pytest.raises(VoiceProtocolError):
            await service.handle_audio(session, big)
        await _send(service, session, "session.end", {}, revision=1)

    _run(run())


def test_voice_text_before_context_update_is_refused(live_env):
    async def run():
        service = _service()
        session = await service.open_session({"language": "en", "incident_id": INCIDENT})
        session.expected_client_sequence += 1
        with pytest.raises(VoiceProtocolError):
            await _send(service, session, "text.input", {"text": "difficulty breathing"}, turn_id="T-1")

    _run(run())
