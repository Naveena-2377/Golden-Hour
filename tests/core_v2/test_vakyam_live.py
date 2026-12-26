"""Live Vakyam AI checks: Tamil, English, Tanglish. Owner: M1.

Opt-in only: runs with `-m live` and needs VAKYAM_API_KEY and VAKYAM_VOICE_NAME in the environment.
Asserts on audio shape and records latency. Never prints the key. Does not run in CI.
"""
from __future__ import annotations

import asyncio
import os
import time

import pytest

from core_v2.providers.vakyam_tts import VakyamTTS

pytestmark = pytest.mark.live

_READY = bool(os.environ.get("VAKYAM_API_KEY", "").strip() and os.environ.get("VAKYAM_VOICE_NAME", "").strip())
requires_vakyam = pytest.mark.skipif(not _READY, reason="VAKYAM_API_KEY and VAKYAM_VOICE_NAME not set")

SAMPLES = {
    "en": "Please stay calm. Help is on the way. Keep the patient still.",
    "ta": "அமைதியாக இருங்கள். உதவி வந்து கொண்டிருக்கிறது.",
    "tanglish": "Konjam amaidhiya irunga. Help varudhu. Patient-ah asaiyaama vachirunga.",
}


async def _collect(agen):
    return [c async for c in agen]


@requires_vakyam
@pytest.mark.parametrize("lang", ["en", "ta", "tanglish"])
def test_live_synthesize_returns_pcm(lang):
    started = time.perf_counter()
    chunks = asyncio.run(_collect(VakyamTTS().synthesize(SAMPLES[lang], language=lang)))
    elapsed = time.perf_counter() - started
    pcm = b"".join(chunks)
    assert pcm, "no audio returned"
    assert len(pcm) % 2 == 0, "16-bit PCM must have an even byte count"
    print(f"\nvakyam {lang}: {len(pcm)} bytes, {elapsed:.2f}s total")


@requires_vakyam
def test_live_stream_returns_pcm():
    chunks = asyncio.run(_collect(VakyamTTS().stream(SAMPLES["en"], language="en")))
    assert b"".join(chunks)
