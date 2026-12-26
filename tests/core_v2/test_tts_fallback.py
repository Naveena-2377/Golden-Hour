"""Mock tests for FallbackTTS (Vakyam first, Sarvam before any audio). No network. Owner: M1."""
from __future__ import annotations

import asyncio

import pytest

from core_v2.errors import InvalidRequest, ProviderUnavailable, RequestTimeout
from core_v2.providers.tts_fallback import FallbackTTS


class _Fake:
    def __init__(self, chunks=(), error=None):
        self._chunks = list(chunks)
        self._error = error
        self.calls = 0

    async def synthesize(self, text, *, language):
        self.calls += 1
        if self._error is not None:
            raise self._error
        for c in self._chunks:
            yield c

    async def stream(self, text, *, language):
        async for c in self.synthesize(text, language=language):
            yield c


def _collect(agen):
    async def run():
        return [c async for c in agen]
    return asyncio.run(run())


def test_primary_success_does_not_call_fallback():
    primary, fallback = _Fake([b"a", b"b"]), _Fake([b"SARVAM"])
    out = _collect(FallbackTTS(primary=primary, fallback=fallback).synthesize("Hi.", language="en"))
    assert out == [b"a", b"b"] and fallback.calls == 0


@pytest.mark.parametrize("error", [
    ProviderUnavailable("down", details={"reason": "unavailable", "status": 503}),
    ProviderUnavailable("net", details={"reason": "network"}),
    RequestTimeout("slow"),
])
def test_falls_back_to_sarvam_when_vakyam_fails_before_audio(error):
    primary, fallback = _Fake(error=error), _Fake([b"SARVAM"])
    out = _collect(FallbackTTS(primary=primary, fallback=fallback).synthesize("Hi.", language="ta"))
    assert out == [b"SARVAM"] and fallback.calls == 1


def test_stream_falls_back_the_same_way():
    primary = _Fake(error=ProviderUnavailable("down", details={"reason": "rate_limit"}))
    fallback = _Fake([b"S1", b"S2"])
    assert _collect(FallbackTTS(primary=primary, fallback=fallback).stream("Hi.", language="en")) == [b"S1", b"S2"]


def test_invalid_request_is_not_retried():
    primary, fallback = _Fake(error=InvalidRequest("bad")), _Fake([b"S"])
    with pytest.raises(InvalidRequest):
        _collect(FallbackTTS(primary=primary, fallback=fallback).synthesize("", language="en"))
    assert fallback.calls == 0


def test_failure_after_audio_started_is_raised_not_replayed():
    class _Breaks:
        async def synthesize(self, text, *, language):
            yield b"first"
            raise ProviderUnavailable("cut", details={"reason": "network"})

    fallback = _Fake([b"SARVAM"])
    with pytest.raises(ProviderUnavailable):
        _collect(FallbackTTS(primary=_Breaks(), fallback=fallback).synthesize("Hi.", language="en"))
    assert fallback.calls == 0


def test_both_failing_raises_fallback_error_without_secrets(monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-test-FAKE-0000000000")
    primary = _Fake(error=ProviderUnavailable("v", details={"reason": "auth"}))
    fallback = _Fake(error=ProviderUnavailable("s", details={"reason": "not_configured"}))
    with pytest.raises(ProviderUnavailable) as err:
        _collect(FallbackTTS(primary=primary, fallback=fallback).synthesize("Hi.", language="en"))
    assert err.value.details["reason"] == "not_configured"
    assert "FAKE" not in str(err.value)
