"""Vakyam AI TTS adapter tests. No network: httpx.MockTransport only. Owner: M1 (voice integration).

Request shape comes from the official `vakyamai` SDK 0.1.6 source. Live checks are separate (test_provider_live).
"""
from __future__ import annotations

import asyncio
import base64
import json

import httpx
import pytest

from core_v2.errors import InvalidRequest, ProviderUnavailable, RequestTimeout
from core_v2.providers.vakyam_tts import (
    LANGUAGE_CODES,
    VAKYAM_GENERATE_URL,
    VAKYAM_STREAM_URL,
    VakyamTTS,
)

FAKE_KEY = "vk_test_" + "x" * 32  # never a real key
FAKE_VOICE = "test-voice"
PCM = bytes(range(64)) * 4  # 256 bytes, even length


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("ENABLE_REAL_VOICE", "true")
    monkeypatch.setenv("VAKYAM_API_KEY", FAKE_KEY)
    monkeypatch.setenv("VAKYAM_VOICE_NAME", FAKE_VOICE)
    monkeypatch.delenv("VAKYAM_TTS_MODEL", raising=False)


def _run(coro):
    return asyncio.run(coro)


async def _collect(agen):
    return [c async for c in agen]


def _generate_ok(audio: bytes = PCM, fmt: str = "pcm"):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"audio": base64.b64encode(audio).decode(), "format": fmt,
                                         "duration_seconds": 0.01, "characters_used": 5})
    return handler


def _status(code: int, body: dict | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(code, json=body or {"detail": "error"})
    return handler


def test_generate_sends_bearer_auth_and_documented_fields():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        seen["body"] = json.loads(request.content)
        return _generate_ok()(request)

    chunks = _run(_collect(VakyamTTS(transport=httpx.MockTransport(handler)).synthesize("Hello.", language="en")))
    assert seen["url"] == VAKYAM_GENERATE_URL
    assert seen["auth"] == f"Bearer {FAKE_KEY}"
    assert seen["body"] == {
        "text": "Hello.", "model_id": "raaga-v1", "voice": FAKE_VOICE, "language": "en-IN",
        "output_format": "pcm", "sample_rate": 24000, "speed": 1.0,
    }
    assert b"".join(chunks) == PCM


@pytest.mark.parametrize("lang,code", [("en", "en-IN"), ("ta", "ta-IN"), ("tanglish", "en-IN")])
def test_language_codes_for_english_tamil_and_tanglish(lang, code):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["language"] = json.loads(request.content)["language"]
        return _generate_ok()(request)

    _run(_collect(VakyamTTS(transport=httpx.MockTransport(handler)).synthesize("Vanakkam.", language=lang)))
    assert seen["language"] == code == LANGUAGE_CODES[lang]


def test_wav_container_is_stripped_to_pcm():
    wav = b"RIFF" + b"\x00" * 4 + b"WAVE" + b"fmt " + b"\x10\x00\x00\x00" + b"\x00" * 16 + b"data" + b"\x00\x00\x00\x00" + PCM
    chunks = _run(_collect(VakyamTTS(transport=httpx.MockTransport(_generate_ok(wav, "wav"))).synthesize("Hi.", language="en")))
    assert b"".join(chunks) == PCM


def test_custom_model_from_environment(monkeypatch):
    monkeypatch.setenv("VAKYAM_TTS_MODEL", "raaga-v1")
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["model"] = json.loads(request.content)["model_id"]
        return _generate_ok()(request)

    _run(_collect(VakyamTTS(transport=httpx.MockTransport(handler)).synthesize("Hi.", language="en")))
    assert seen["model"] == "raaga-v1"


def test_missing_voice_name_is_not_configured(monkeypatch):
    monkeypatch.delenv("VAKYAM_VOICE_NAME")
    with pytest.raises(ProviderUnavailable) as err:
        _run(_collect(VakyamTTS(transport=httpx.MockTransport(_generate_ok())).synthesize("Hi.", language="en")))
    assert err.value.details["reason"] == "not_configured"


def test_disabled_flag_refuses_before_any_request(monkeypatch):
    monkeypatch.setenv("ENABLE_REAL_VOICE", "false")
    called = []

    def handler(request):
        called.append(request)
        return _generate_ok()(request)

    with pytest.raises(ProviderUnavailable) as err:
        _run(_collect(VakyamTTS(transport=httpx.MockTransport(handler)).synthesize("Hi.", language="en")))
    assert err.value.details["reason"] == "provider_disabled"
    assert called == []


@pytest.mark.parametrize("code,reason", [(401, "auth"), (403, "auth"), (402, "credits"), (429, "rate_limit"),
                                         (503, "unavailable"), (422, "bad_request"), (500, "http_status")])
def test_http_errors_map_to_reasons_without_leaking_key(code, reason):
    with pytest.raises(ProviderUnavailable) as err:
        _run(_collect(VakyamTTS(transport=httpx.MockTransport(_status(code))).synthesize("Hi.", language="en")))
    assert err.value.details == {"reason": reason, "status": code}
    assert FAKE_KEY not in str(err.value)


def test_timeout_and_network_errors():
    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    def network(request):
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(RequestTimeout):
        _run(_collect(VakyamTTS(transport=httpx.MockTransport(timeout)).synthesize("Hi.", language="en")))
    with pytest.raises(ProviderUnavailable) as err:
        _run(_collect(VakyamTTS(transport=httpx.MockTransport(network)).synthesize("Hi.", language="en")))
    assert err.value.details["reason"] == "network"


@pytest.mark.parametrize("body", [
    {"audio": "!!not-base64!!", "format": "pcm"},
    {"audio": base64.b64encode(PCM).decode(), "format": "mp3"},
    {"format": "pcm"},
    ["not", "a", "dict"],
])
def test_bad_responses_are_rejected(body):
    handler = lambda request: httpx.Response(200, json=body)  # noqa: E731
    with pytest.raises(ProviderUnavailable) as err:
        _run(_collect(VakyamTTS(transport=httpx.MockTransport(handler)).synthesize("Hi.", language="en")))
    assert err.value.details["reason"] == "bad_response"


def test_empty_audio_is_rejected():
    with pytest.raises(ProviderUnavailable) as err:
        _run(_collect(VakyamTTS(transport=httpx.MockTransport(_generate_ok(b""))).synthesize("Hi.", language="en")))
    assert err.value.details["reason"] == "empty"


def test_request_validation_happens_before_network():
    called = []
    tts = VakyamTTS(transport=httpx.MockTransport(lambda r: called.append(r) or _generate_ok()(r)))
    with pytest.raises(InvalidRequest):
        _run(_collect(tts.synthesize("", language="en")))
    with pytest.raises(InvalidRequest):
        _run(_collect(tts.synthesize("x" * 2001, language="en")))
    with pytest.raises(InvalidRequest):
        _run(_collect(tts.synthesize("Hi.", language="fr")))
    assert called == []


def test_stream_yields_raw_pcm_and_uses_stream_endpoint():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, content=PCM)

    chunks = _run(_collect(VakyamTTS(transport=httpx.MockTransport(handler)).stream("Hi.", language="ta")))
    assert seen == {"url": VAKYAM_STREAM_URL, "auth": f"Bearer {FAKE_KEY}"}
    assert b"".join(chunks) == PCM


def test_stream_strips_wav_header():
    wav = b"RIFF" + b"\x00" * 4 + b"WAVE" + b"fmt " + b"\x10\x00\x00\x00" + b"\x00" * 16 + b"data" + b"\x00\x00\x00\x00" + PCM
    handler = lambda request: httpx.Response(200, content=wav)  # noqa: E731
    chunks = _run(_collect(VakyamTTS(transport=httpx.MockTransport(handler)).stream("Hi.", language="en")))
    assert b"".join(chunks) == PCM


def test_stream_error_status_before_audio():
    with pytest.raises(ProviderUnavailable) as err:
        _run(_collect(VakyamTTS(transport=httpx.MockTransport(_status(503))).stream("Hi.", language="en")))
    assert err.value.details == {"reason": "unavailable", "status": 503}


def test_repr_has_no_secret():
    assert FAKE_KEY not in repr(VakyamTTS())
